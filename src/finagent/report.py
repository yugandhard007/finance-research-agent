"""Render a ResearchReport as Markdown."""
from __future__ import annotations

from .models import ResearchReport


def _v(x, unit=""):
    if isinstance(x, int) and 1900 < x < 2100:
        return str(x)
    return "n/a" if x is None else f"{x:,}{unit}" if isinstance(x, (int, float)) else str(x)


def to_markdown(r: ResearchReport) -> str:
    m = r.memo
    out = [f"# {m.title}", "", f"> {r.question}", "", "## Summary", m.executive_summary, ""]
    cols = ["fiscal_year", "revenue", "revenue_growth_pct", "gross_margin_pct", "operating_margin_pct",
            "fcf_margin_pct", "roe_pct", "debt_to_equity", "pe_ratio", "ev_to_revenue"]
    heads = ["FY", "Revenue $M", "Growth %", "Gross %", "Op. %", "FCF %", "ROE %", "D/E", "P/E", "EV/Rev"]
    out += ["## Key metrics", "", "| Ticker | " + " | ".join(heads) + " |", "|---" * (len(heads) + 1) + "|"]
    order = r.plan.focus_tickers + [t for t in r.metrics if t not in r.plan.focus_tickers]
    for t in [t for t in order if t in r.metrics]:
        x = r.metrics[t]
        tag = "" if t in r.plan.focus_tickers else " (peer)"
        out.append(f"| {t}{tag} | " + " | ".join(_v(getattr(x, c)) for c in cols) + " |")
    out += ["", "## Growth and profitability", m.growth_and_profitability, "",
            "## Valuation", m.valuation_view, "", "## Balance sheet and risks", m.balance_sheet_and_risks, "",
            "## Screen signal (rules table)", ""]
    for t, s in r.scorecards.items():
        out.append(f"- **{t}: {s.signal}** (total {s.total:+d}): " + "; ".join(s.reasons))
    out += ["", "## What changed since the last run", m.what_changed, "", "## Conclusion", m.conclusion, "",
            "## Data checks", f"- Valid: {r.validation.is_valid}"]
    out += [f"- Error: {e}" for e in r.validation.errors] + [f"- Warning: {w}" for w in r.validation.warnings]
    out += [f"- Gap: {g}" for g in r.validation.gaps[:10]]
    out += ["", "## Provenance",
            f"- Planner: {r.plan.planner}; writer: {r.writer}; run time {r.run_seconds}s",
            f"- Numbers in memo traced to computed facts: {r.grounding['grounded_rate']:.0%} "
            f"({r.grounding['numbers_checked']} checked, ungrounded: {r.grounding['ungrounded'] or 'none'})"]
    out += [f"- {t}: {d}" for t, d in r.data_as_of.items()]
    out += ["", "_Sources: SEC EDGAR XBRL company facts (10-K), Yahoo Finance daily prices. "
            "For research and education; not investment advice._"]
    return "\n".join(out)
