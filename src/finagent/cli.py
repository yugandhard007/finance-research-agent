"""Command line.

    python -m finagent "Analyze NVIDIA vs AMD and Intel" [--approve-plan] [--offline]
    python -m finagent rank AAPL MSFT NVDA KO     # rank a watchlist with the same rules
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config
from .agent import research_sync
from .models import ResearchPlan
from .planner import build_tasks
from .report import to_markdown


def _interactive_gate(plan: ResearchPlan) -> ResearchPlan | None:
    print(f"\nPlan ({plan.planner}): focus {plan.focus_tickers}, peers {plan.peer_tickers}")
    for t in plan.sub_tasks:
        print(f"  [{t.id}] {t.kind:<12} {','.join(t.tickers):<6} deps={t.depends_on}")
    ans = input("Approve? [y]es / [n]o / edit peers (comma list): ").strip()
    if ans.lower() in ("", "y", "yes"):
        return plan
    if ans.lower() in ("n", "no"):
        return None
    peers = [p.strip().upper() for p in ans.split(",") if p.strip()]
    needs_val = any(t.kind == "valuation" for t in plan.sub_tasks)
    return plan.model_copy(update={"peer_tickers": peers, "sub_tasks": build_tasks(plan.focus_tickers, peers, needs_val)})


def rank(tickers: list[str]) -> int:
    from .scoring import score
    from .tools.fundamentals import get_company_metrics, get_history, peer_multiples, run_dcf
    ms = {t: get_company_metrics(t) for t in tickers}
    rows = []
    for t, m in ms.items():
        h = get_history(t)
        v = peer_multiples(m, [x for k, x in ms.items() if k != t],
                           run_dcf(m, h, discount_rate=config.DISCOUNT_RATE, terminal_growth=config.TERMINAL_GROWTH))
        rows.append(score(m, h, v))
    rows.sort(key=lambda s: -s.total)
    print("| Rank | Ticker | Signal | Total | Growth | Quality | Balance sheet | Valuation |")
    print("|---|---|---|---|---|---|---|---|")
    for i, s in enumerate(rows, 1):
        print(f"| {i} | {s.ticker} | {s.signal} | {s.total:+d} | {s.growth:+d} | {s.quality:+d} | "
              f"{s.balance_sheet:+d} | {s.valuation:+d} |")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "rank":
        return rank([t.upper() for t in argv[1:]])
    ap = argparse.ArgumentParser(prog="finagent", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question")
    ap.add_argument("--approve-plan", action="store_true", help="pause for an analyst to approve the plan")
    ap.add_argument("--offline", action="store_true", help="rules planner + template writer, no LLM calls")
    ap.add_argument("--discount-rate", type=float, help="DCF discount rate, e.g. 0.10")
    ap.add_argument("--terminal-growth", type=float, help="DCF terminal growth, e.g. 0.025")
    ap.add_argument("--out", default=str(config.ROOT / "output"))
    a = ap.parse_args(argv)
    if a.discount_rate is not None:
        config.DISCOUNT_RATE = a.discount_rate
    if a.terminal_growth is not None:
        config.TERMINAL_GROWTH = a.terminal_growth
    r = research_sync(a.question, approve_plan=_interactive_gate if a.approve_plan else None,
                      use_llm=False if a.offline else None)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    slug = "_".join(r.plan.focus_tickers).lower() or "report"
    (out / f"{slug}.json").write_text(r.model_dump_json(indent=2))
    (out / f"{slug}.md").write_text(to_markdown(r))
    print(to_markdown(r))
    print(f"\nSaved {out / (slug + '.md')} and .json", file=sys.stderr)
    return 0 if r.validation.is_valid else 2


if __name__ == "__main__":
    raise SystemExit(main())
