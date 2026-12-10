"""Evaluation harness: dataset -> pipeline -> metrics -> scorecard -> release gate.

Runs fully offline against the committed snapshot. If an Anthropic credential is
set, it also scores the LLM planner and LLM writer (--llm).

    python evals/run_evals.py            # offline suite
    python evals/run_evals.py --llm      # plus LLM planner/writer
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("FINAGENT_MEMORY_DB", str(ROOT / "output" / "eval_memory.sqlite"))

from finagent import grounding  # noqa: E402
from finagent.agent import research_sync  # noqa: E402
from finagent.models import ResearchPlan, SubTask, TaskStatus  # noqa: E402
from finagent.planner import make_plan  # noqa: E402
from finagent.tools import sec  # noqa: E402
from finagent.tools.fundamentals import get_company_metrics  # noqa: E402
from finagent.universe import COMPANIES  # noqa: E402
from finagent.validator import validate  # noqa: E402
from finagent.writer import memo_text  # noqa: E402

GATE = {
    "data_accuracy": 1.00,
    "planner_focus_exact": 0.90,
    "planner_peer_policy": 0.90,
    "validator_fault_recall": 0.95,
    "validator_clean_error_rate_max": 0.0,
    "grounding_fake_recall": 0.95,
    "grounding_real_false_flag_max": 0.02,
    "e2e_success": 0.95,
}


def eval_data_accuracy() -> dict:
    g = json.loads((ROOT / "evals" / "golden_facts.json").read_text())["facts"]
    rows, ok = [], 0
    for f in g:
        _, years = sec.fiscal_years(f["ticker"], n=10)
        got = next((getattr(y, f["field"]) for y in years if y.fiscal_year == f["fiscal_year"]), None)
        hit = got is not None and abs(got - f["value"]) < 1.0
        ok += hit
        rows.append({**f, "got": got, "ok": hit})
    return {"score": ok / len(g), "n": len(g), "misses": [r for r in rows if not r["ok"]]}


def eval_planner(use_llm: bool) -> dict:
    cases = [json.loads(line) for line in (ROOT / "evals" / "planner_cases.jsonl").read_text().splitlines() if line]
    exact = peer_ok = 0
    misses = []
    for c in cases:
        p = make_plan(c["q"], use_llm=use_llm)
        e = set(p.focus_tickers) == set(c["focus"])
        if "peers_any_of" in c:
            pk = bool(p.peer_tickers) and set(p.peer_tickers) <= set(c["peers_any_of"])
        elif c.get("peers_none"):
            pk = not p.peer_tickers
        else:
            pk = True
        exact += e
        peer_ok += pk
        if not (e and pk):
            misses.append({"q": c["q"], "expected": c["focus"], "got": p.focus_tickers, "peers": p.peer_tickers})
    n = len(cases)
    return {"focus_exact": exact / n, "peer_policy": peer_ok / n, "n": n, "misses": misses}


# A fault only applies where its inputs exist (e.g. Oracle reports no gross profit,
# so "operating margin above gross margin" cannot be injected there).
APPLIES = {"operating_above_gross": lambda m: m.gross_margin_pct is not None}

FAULTS = {
    # name: (mutation, expected bucket)
    "revenue_unit_error": (lambda m: m.model_copy(update={"revenue_growth_pct": (m.revenue_growth_pct or 5) * 1000}), "errors"),
    "operating_above_gross": (lambda m: m.model_copy(update={"operating_margin_pct": (m.gross_margin_pct or 50) + 5}), "errors"),
    "negative_revenue": (lambda m: m.model_copy(update={"revenue": -abs(m.revenue or 1)}), "errors"),
    "gross_margin_impossible": (lambda m: m.model_copy(update={"gross_margin_pct": 140.0}), "errors"),
    "negative_price": (lambda m: m.model_copy(update={"price": -1.0}), "errors"),
    "stale_filing": (lambda m: m.model_copy(update={"period_end": "2022-06-30"}), "warnings"),
}


def eval_validator() -> dict:
    today = date(2026, 12, 9)
    clean_err, per_fault, applicable = 0, {k: 0 for k in FAULTS}, {k: 0 for k in FAULTS}
    tickers = list(COMPANIES)
    for tk in tickers:
        m = get_company_metrics(tk)
        plan = ResearchPlan(question="eval", focus_tickers=[tk], sub_tasks=[
            SubTask(id=1, kind="fundamentals", tickers=[tk], description="", status=TaskStatus.COMPLETED)])
        clean = validate(plan, {tk: m}, today=today)
        clean_err += bool(clean.errors)
        for name, (mut, bucket) in FAULTS.items():
            if not APPLIES.get(name, lambda _m: True)(m):
                continue
            applicable[name] += 1
            res = validate(plan, {tk: mut(m)}, today=today)
            new = set(getattr(res, bucket)) - set(getattr(clean, bucket))
            per_fault[name] += bool(new)
    # missing-ticker gap
    plan = ResearchPlan(question="eval", focus_tickers=["NVDA", "AMD"], sub_tasks=[])
    missing_caught = any("No metrics for AMD" in g for g in validate(plan, {"NVDA": get_company_metrics("NVDA")}, today=today).gaps)
    n = len(tickers)
    detections = sum(per_fault.values()) + missing_caught
    total = sum(applicable.values()) + 1
    return {"fault_recall": detections / total, "clean_error_rate": clean_err / n, "n_injections": total,
            "per_fault_recall": {k: v / applicable[k] for k, v in per_fault.items()},
            "missing_ticker_caught": missing_caught, "n_companies": n}


def eval_grounding(reports) -> dict:
    """Plant fabricated numbers (a real percentage of that company moved by 7-15%) and
    real ones in memo-style sentences, and check which the grounding check flags."""
    from finagent.writer import fact_sheet
    rng = random.Random(7)
    fake_total = fake_caught = real_total = real_flagged = 0
    for r in reports:
        facts = json.loads(json.dumps(fact_sheet(r.metrics, r.history, r.valuations, r.scorecards,
                                                 r.validation, r.changes_since_last_run), default=str))
        for _ in range(5):
            tk = rng.choice(sorted(r.metrics))  # sorted: fetch order varies between runs
            kinds: dict = {}
            grounding.collect_facts({"metrics": {tk: facts["metrics"][tk]}}, kinds=kinds)
            vals = [v for v in kinds.get("pct", []) if abs(v) > 5 and not float(v).is_integer()]
            if not vals:
                continue
            v = rng.choice(vals)
            real = f"{tk} reported {v:.1f}% in its latest fiscal year."
            fake = f"{tk} reported {v * rng.choice([1.07, 0.91, 1.15]):.1f}% in its latest fiscal year."
            real_total += 1
            real_flagged += bool(grounding.check(real, facts)["ungrounded"])
            fake_total += 1
            fake_caught += bool(grounding.check(fake, facts)["ungrounded"])
    return {"fake_recall": fake_caught / fake_total, "real_false_flag": real_flagged / real_total,
            "n_fake": fake_total, "n_real": real_total}


def eval_e2e(use_llm: bool) -> tuple[dict, list]:
    cases = [json.loads(line) for line in (ROOT / "evals" / "planner_cases.jsonl").read_text().splitlines() if line]
    ok, lat, grounded, reports, fails, per_q = 0, [], [], [], [], []
    for c in cases:
        t0 = time.perf_counter()
        try:
            r = research_sync(c["q"], use_llm=use_llm, remember=False)
            reports.append(r)
            good = bool(r.scorecards) and not r.validation.errors
            ok += good
            grounded.append(r.grounding["grounded_rate"])
            per_q.append({"q": c["q"], "planner": r.plan.planner, "writer": r.writer,
                          "grounded_rate": r.grounding["grounded_rate"], "ungrounded": r.grounding["ungrounded"]})
            if not good:
                fails.append({"q": c["q"], "errors": r.validation.errors})
        except Exception as e:  # noqa: BLE001
            fails.append({"q": c["q"], "exception": f"{type(e).__name__}: {e}"})
        lat.append(time.perf_counter() - t0)
    return ({"success": ok / len(cases), "n": len(cases), "grounded_rate_mean": round(statistics.mean(grounded), 3),
             "grounded_rate_min": min(grounded), "latency_p50_s": round(statistics.median(lat), 3),
             "latency_max_s": round(max(lat), 3), "failures": fails, "per_question": per_q}, reports)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true")
    a = ap.parse_args()
    from finagent import config
    res = {"run": {"model": config.MODEL if a.llm else None, "effort": config.EFFORT if a.llm else None,
                   "date": date.today().isoformat()},
           "data": eval_data_accuracy(), "planner_rules": eval_planner(False)}
    if a.llm:
        res["planner_llm"] = eval_planner(True)
    res["validator"] = eval_validator()
    res["e2e"], reports = eval_e2e(a.llm)
    res["grounding"] = eval_grounding(reports)

    checks = {
        "data_accuracy": res["data"]["score"] >= GATE["data_accuracy"],
        "planner_focus_exact": res["planner_rules"]["focus_exact"] >= GATE["planner_focus_exact"],
        "planner_peer_policy": res["planner_rules"]["peer_policy"] >= GATE["planner_peer_policy"],
        "validator_fault_recall": res["validator"]["fault_recall"] >= GATE["validator_fault_recall"],
        "validator_clean_error_rate": res["validator"]["clean_error_rate"] <= GATE["validator_clean_error_rate_max"],
        "grounding_fake_recall": res["grounding"]["fake_recall"] >= GATE["grounding_fake_recall"],
        "grounding_real_false_flag": res["grounding"]["real_false_flag"] <= GATE["grounding_real_false_flag_max"],
        "e2e_success": res["e2e"]["success"] >= GATE["e2e_success"],
    }
    res["gate"] = {"passed": all(checks.values()), "checks": checks, "thresholds": GATE}
    out = ROOT / "evals" / "results"
    out.mkdir(exist_ok=True)
    (out / ("latest_llm.json" if a.llm else "latest.json")).write_text(json.dumps(res, indent=2, default=str))

    v = res["validator"]
    lines = [
        "| Eval | Result | Gate |", "|---|---|---|",
        f"| 10-K figure extraction vs reported values | {res['data']['score']:.0%} ({res['data']['n']} figures) | 100% |",
        f"| Planner picks the right companies (rules) | {res['planner_rules']['focus_exact']:.0%} ({res['planner_rules']['n']} questions) | ≥90% |",
        f"| Planner peer policy (rules) | {res['planner_rules']['peer_policy']:.0%} | ≥90% |",
    ]
    if a.llm:
        lines.append(f"| Planner picks the right companies (LLM) | {res['planner_llm']['focus_exact']:.0%} | report only |")
    lines += [
        f"| Validator catches injected faults | {v['fault_recall']:.0%} ({v['n_injections']} injected faults across {v['n_companies']} companies) | ≥95% |",
        f"| Validator errors on clean data | {v['clean_error_rate']:.0%} | 0% |",
        f"| Grounding check catches fabricated numbers | {res['grounding']['fake_recall']:.0%} ({res['grounding']['n_fake']}) | ≥95% |",
        f"| Grounding check flags real numbers | {res['grounding']['real_false_flag']:.0%} ({res['grounding']['n_real']}) | ≤2% |",
        f"| End-to-end runs with a valid report | {res['e2e']['success']:.0%} ({res['e2e']['n']} questions) | ≥95% |",
        f"| Memo numbers traced to facts (mean / min) | {res['e2e']['grounded_rate_mean']:.0%} / {res['e2e']['grounded_rate_min']:.0%} | report only |",
        f"| Latency per question (p50 / max) | {res['e2e']['latency_p50_s']}s / {res['e2e']['latency_max_s']}s | report only |",
        "", f"**Release gate: {'PASS' if res['gate']['passed'] else 'FAIL'}**",
    ]
    md = "\n".join(lines)
    (out / ("latest_llm.md" if a.llm else "latest.md")).write_text(md + "\n")
    print(md)
    for k in ("data", "planner_rules", "e2e"):
        miss = res[k].get("misses") or res[k].get("failures")
        if miss:
            print(f"\n{k} misses:", json.dumps(miss, indent=1, default=str))
    return 0 if res["gate"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
