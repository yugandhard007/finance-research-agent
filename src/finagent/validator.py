"""Deterministic checks between research and writing. No LLM in this file.

Three buckets with different consequences:
- errors: numbers that cannot be right -> the run is invalid, the planner re-plans
- warnings: possible but unusual -> must be mentioned in the memo
- gaps: missing pieces -> reported, confidence is lowered
"""
from __future__ import annotations

from datetime import date

from .models import CompanyMetrics, HistoryStats, ResearchPlan, TaskStatus, ValidationResult

STALE_DAYS = 456  # ~15 months after fiscal year end, a newer 10-K should exist


def validate(plan: ResearchPlan, metrics: dict[str, CompanyMetrics],
             history: dict[str, HistoryStats] | None = None, *, today: date | None = None) -> ValidationResult:
    today = today or date.today()
    errors: list[str] = []
    warnings: list[str] = []
    gaps: list[str] = []

    for t in plan.sub_tasks:
        if t.status != TaskStatus.COMPLETED:
            gaps.append(f"Task {t.id} ({t.kind} {','.join(t.tickers)}) {t.status.value}")
    for tk in plan.focus_tickers + plan.peer_tickers:
        if tk not in metrics:
            gaps.append(f"No metrics for {tk}")

    for tk, m in metrics.items():
        # Impossible values
        if m.revenue is not None and m.revenue <= 0:
            errors.append(f"{tk}: revenue {m.revenue} is not positive")
        if m.gross_margin_pct is not None and not -100 <= m.gross_margin_pct <= 100:
            errors.append(f"{tk}: gross margin {m.gross_margin_pct}% is impossible")
        if (m.gross_margin_pct is not None and m.operating_margin_pct is not None
                and m.operating_margin_pct > m.gross_margin_pct + 0.05):
            errors.append(f"{tk}: operating margin {m.operating_margin_pct}% is above gross margin {m.gross_margin_pct}%")
        if m.revenue_growth_pct is not None and abs(m.revenue_growth_pct) > 300:
            errors.append(f"{tk}: revenue growth {m.revenue_growth_pct}% looks like a unit error")
        if m.price is not None and m.price <= 0:
            errors.append(f"{tk}: price {m.price} is not positive")
        # Unusual values
        if m.revenue_growth_pct is not None and 100 < abs(m.revenue_growth_pct) <= 300:
            warnings.append(f"{tk}: revenue growth of {m.revenue_growth_pct}% is extreme; check for acquisitions")
        if m.pe_ratio is not None and m.pe_ratio > 100:
            warnings.append(f"{tk}: P/E of {m.pe_ratio} is extreme; earnings are depressed or one-off")
        if m.eps_diluted is not None and m.eps_diluted <= 0:
            warnings.append(f"{tk}: diluted EPS is {m.eps_diluted}, so P/E is not meaningful")
        if m.roe_pct is not None and m.roe_pct > 100:
            warnings.append(f"{tk}: ROE of {m.roe_pct}% is inflated by a small equity base (buybacks)")
        if m.net_margin_pct is not None and m.operating_margin_pct is not None and m.net_margin_pct > m.operating_margin_pct + 15:
            warnings.append(f"{tk}: net margin {m.net_margin_pct}% far above operating margin; one-off gains likely")
        if m.fcf is not None and m.fcf < 0:
            warnings.append(f"{tk}: free cash flow is negative ({m.fcf} $M)")
        if m.market_cap is not None and m.revenue and m.market_cap / m.revenue > 60:
            warnings.append(f"{tk}: market cap is over 60x revenue; check the share count")
        days_old = (today - date.fromisoformat(m.period_end)).days
        if days_old > STALE_DAYS:
            warnings.append(f"{tk}: latest 10-K is for the year ended {m.period_end} ({days_old} days ago)")
        # Missing pieces
        for field in ("revenue", "operating_margin_pct", "fcf", "debt_to_equity", "price"):
            if getattr(m, field) is None:
                gaps.append(f"{tk}: {field} not available in filings/price data")
        if history and tk in history and history[tk].revenue_cagr_3y_pct is None:
            gaps.append(f"{tk}: fewer than 4 fiscal years of revenue, no 3-year CAGR")

    # Fiscal calendars: comparing a September year with a January year is a known trap.
    months = {tk: m.fiscal_year_end_month for tk, m in metrics.items()}
    if len(set(months.values())) > 1:
        desc = ", ".join(f"{tk} ends month {mo}" for tk, mo in sorted(months.items()))
        warnings.append(f"Fiscal years end in different months ({desc}); 'FY' figures cover different calendar periods")

    return ValidationResult(is_valid=not errors and not any(g.startswith("No metrics") for g in gaps),
                            errors=errors, warnings=warnings, gaps=gaps)
