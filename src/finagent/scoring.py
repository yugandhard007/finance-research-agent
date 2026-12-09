"""A rules table turns numbers into a screen signal. The LLM never picks the signal.

Each pillar scores -1, 0 or +1. Total >= 2 -> Positive, <= -1 -> Negative, else Neutral.
This is a research screen, not investment advice.
"""
from __future__ import annotations

from .models import CompanyMetrics, HistoryStats, Scorecard, Valuation


def _band(x: float | None, lo: float, hi: float) -> int:
    if x is None:
        return 0
    return 1 if x >= hi else (-1 if x < lo else 0)


def score(m: CompanyMetrics, h: HistoryStats | None, v: Valuation | None) -> Scorecard:
    reasons = []
    growth_basis = h.revenue_cagr_3y_pct if h and h.revenue_cagr_3y_pct is not None else m.revenue_growth_pct
    growth = _band(growth_basis, 0, 10)
    reasons.append(f"growth {growth:+d}: 3y revenue CAGR {growth_basis}% (bands <0 / >=10)")

    q_parts = [_band(m.operating_margin_pct, 10, 25), _band(m.fcf_margin_pct, 5, 15)]
    quality = max(-1, min(1, sum(q_parts)))
    reasons.append(f"quality {quality:+d}: operating margin {m.operating_margin_pct}%, FCF margin {m.fcf_margin_pct}%")

    if m.debt_to_equity is None and m.net_cash is None:
        bs = 0
    elif (m.net_cash or 0) > 0 or (m.debt_to_equity is not None and m.debt_to_equity < 0.5):
        bs = 1
    elif m.debt_to_equity is not None and m.debt_to_equity > 2:
        bs = -1
    else:
        bs = 0
    reasons.append(f"balance sheet {bs:+d}: debt/equity {m.debt_to_equity}, net cash {m.net_cash} $M")

    val_votes = []
    if v and v.dcf_upside_pct is not None:
        val_votes.append(1 if v.dcf_upside_pct > 15 else (-1 if v.dcf_upside_pct < -15 else 0))
    if v and v.pe_premium_vs_peers_pct is not None:
        val_votes.append(1 if v.pe_premium_vs_peers_pct < -20 else (-1 if v.pe_premium_vs_peers_pct > 30 else 0))
    valuation = max(-1, min(1, sum(val_votes))) if val_votes else 0
    reasons.append(f"valuation {valuation:+d}: DCF upside {v.dcf_upside_pct if v else None}%, "
                   f"P/E premium vs peers {v.pe_premium_vs_peers_pct if v else None}%")

    total = growth + quality + bs + valuation
    signal = "Positive" if total >= 2 else ("Negative" if total <= -1 else "Neutral")
    return Scorecard(ticker=m.ticker, growth=growth, quality=quality, balance_sheet=bs,
                     valuation=valuation, total=total, signal=signal, reasons=reasons)
