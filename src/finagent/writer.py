"""Facts -> memo. Two writers share one contract (MemoDraft):
- LLM writer: Claude writes prose from a JSON fact sheet; numbers are then
  checked by grounding.check and ungrounded ones are sent back once for repair.
- Template writer: deterministic, used offline and as the fallback.
"""
from __future__ import annotations

import json

from . import config, grounding, llm
from .models import CompanyMetrics, HistoryStats, MemoDraft, Scorecard, ValidationResult, Valuation

WRITER_SYSTEM = """You are a senior equity research analyst writing a short research memo.
Rules:
- Use ONLY numbers that appear in FACTS. You may round them (215938 $M -> $215.9B, 65.5% -> 65.5%), never compute new ones.
- Money in FACTS is in USD millions unless the field says otherwise.
- The screen signal for each company is given in FACTS; report it, do not change it.
- Mention every validation warning that matters for the conclusion, and say plainly when data is missing.
- Fiscal years differ by company; name the fiscal year when you quote a figure.
- Plain, direct sentences. No investment advice; this is a research screen."""


def fact_sheet(metrics: dict[str, CompanyMetrics], history: dict[str, HistoryStats],
               valuations: dict[str, Valuation], scores: dict[str, Scorecard],
               validation: ValidationResult, changes: list[str]) -> dict:
    return {
        "metrics": {k: v.model_dump(exclude={"sources", "name"}) for k, v in metrics.items()},
        "history": {k: v.model_dump() for k, v in history.items()},
        "valuation": {k: v.model_dump() for k, v in valuations.items()},
        "screen": {k: {"signal": v.signal, "total": v.total, "reasons": v.reasons} for k, v in scores.items()},
        "validation": validation.model_dump(),
        "changes_since_last_run": changes,
    }


def _fmt_money(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"${x / 1e3:,.1f}B" if abs(x) >= 1000 else f"${x:,.1f}M"


def _p(x: float | None, unit: str = "%") -> str:
    return "n/a" if x is None else f"{x}{unit}"


def template_memo(question: str, focus: list[str], metrics, history, valuations, scores,
                  validation: ValidationResult, changes: list[str]) -> MemoDraft:
    names = ", ".join(metrics[t].name for t in focus if t in metrics) or "the requested companies"
    lines_g, lines_v, lines_r = [], [], []
    for t in focus:
        if t not in metrics:
            continue
        m, h, v = metrics[t], history.get(t), valuations.get(t)
        lines_g.append(
            f"{t} (FY{m.fiscal_year}, year ended {m.period_end}): revenue {_fmt_money(m.revenue)}, "
            f"growth {_p(m.revenue_growth_pct)}, gross margin {_p(m.gross_margin_pct)}, "
            f"operating margin {_p(m.operating_margin_pct)}, FCF margin {_p(m.fcf_margin_pct)}."
            + (f" 3-year revenue CAGR {_p(h.revenue_cagr_3y_pct)}; operating margin vs 5-year average "
               f"{_p(h.operating_margin_latest_vs_5y_pp, 'pp')}." if h else ""))
        if v:
            lines_v.append(
                f"{t}: price {_p(m.price, '')} on {m.price_date}, P/E {_p(m.pe_ratio, 'x')} vs peer median "
                f"{_p(v.peer_median_pe, 'x')} (premium {_p(v.pe_premium_vs_peers_pct)}); "
                f"DCF value {_p(v.dcf_value_per_share, '')} per share (upside {_p(v.dcf_upside_pct)}); "
                f"at today's price the same cash-flow path implies an annual return of {_p(v.implied_return_pct)} "
                f"(vs the {_p(v.assumptions.get('discount_rate_pct'))} discount rate)."
                + (" " + " ".join(n.rstrip(".") + "." for n in v.notes) if v.notes else ""))
        lines_r.append(f"{t}: debt/equity {_p(m.debt_to_equity, '')}, net cash {_fmt_money(m.net_cash)}, "
                       f"current ratio {_p(m.current_ratio, '')}, 1-year volatility {_p(m.volatility_1y_pct)}.")
    warn = validation.warnings[:6]
    sig = "; ".join(f"{t}: {scores[t].signal} (score {scores[t].total})" for t in focus if t in scores)
    return MemoDraft(
        title=f"Research memo: {names}",
        executive_summary=f"Question: {question} Screen signals from the rules table: {sig}.",
        growth_and_profitability=" ".join(lines_g) or "No data.",
        valuation_view=" ".join(lines_v) or "Valuation not requested or not available.",
        balance_sheet_and_risks=" ".join(lines_r) + (" Data warnings: " + " | ".join(warn) if warn else ""),
        what_changed=" ".join(changes) or "No earlier runs.",
        conclusion=f"{sig}. Signals come from fixed rules on growth, quality, balance sheet and valuation; "
                   f"they are a research screen, not a recommendation.",
    )


def memo_text(memo: MemoDraft) -> str:
    return "\n".join([memo.executive_summary, memo.growth_and_profitability, memo.valuation_view,
                      memo.balance_sheet_and_risks, memo.what_changed, memo.conclusion])


def write(question: str, focus: list[str], metrics, history, valuations, scores, validation, changes,
          *, use_llm: bool | None = None) -> tuple[MemoDraft, dict, str, dict]:
    facts = fact_sheet(metrics, history, valuations, scores, validation, changes)
    use_llm = config.llm_available() if use_llm is None else use_llm
    if use_llm:
        try:
            user = f"QUESTION:\n{question}\n\nFOCUS: {', '.join(focus)}\n\nFACTS (JSON):\n{json.dumps(facts, indent=1)}"
            memo, usage = llm.parse(WRITER_SYSTEM, user, MemoDraft)
            g = grounding.check(memo_text(memo), facts)
            if g["ungrounded"]:
                fix = (user + "\n\nYour previous memo used numbers that are not in FACTS: "
                       + ", ".join(g["ungrounded"]) + "\nRewrite the memo using only FACTS numbers.")
                memo, usage2 = llm.parse(WRITER_SYSTEM, fix, MemoDraft)
                usage = {k: usage.get(k, 0) + usage2.get(k, 0) if isinstance(usage.get(k), int) else usage2[k]
                         for k in usage2}
                g = grounding.check(memo_text(memo), facts)
                g["repaired"] = True
            return memo, g, f"llm:{config.MODEL}", usage
        except Exception as e:  # noqa: BLE001
            print(f"[writer] LLM writer failed ({type(e).__name__}: {e}); using template")
    memo = template_memo(question, focus, metrics, history, valuations, scores, validation, changes)
    return memo, grounding.check(memo_text(memo), facts), "template", {}
