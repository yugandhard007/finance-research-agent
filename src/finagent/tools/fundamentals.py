"""Tools the executor calls. Plain Python: deterministic, testable, no LLM."""
from __future__ import annotations

from statistics import mean, median

from ..models import CompanyMetrics, FiscalYear, HistoryStats, Valuation
from ..universe import COMPANIES
from . import prices, sec


def _pct(a: float | None, b: float | None, nd: int = 1) -> float | None:
    if a is None or not b:
        return None
    return round(a / b * 100, nd)


def _cagr(first: float | None, last: float | None, years: int) -> float | None:
    if not first or not last or first <= 0 or last <= 0 or years <= 0:
        return None
    return round(((last / first) ** (1 / years) - 1) * 100, 1)


def get_company_metrics(ticker: str) -> CompanyMetrics:
    name, years = sec.fiscal_years(ticker)
    name = COMPANIES.get(ticker, {}).get("name", name)
    if not years:
        raise ValueError(f"No annual 10-K data for {ticker}")
    y, prev = years[-1], (years[-2] if len(years) > 1 else None)
    fcf = (y.operating_cash_flow - y.capex) if y.operating_cash_flow is not None and y.capex is not None else None
    m = CompanyMetrics(
        ticker=ticker, name=name, fiscal_year=y.fiscal_year, period_end=y.period_end,
        fiscal_year_end_month=int(y.period_end[5:7]),
        revenue=round(y.revenue, 1) if y.revenue is not None else None,
        revenue_growth_pct=round((y.revenue / prev.revenue - 1) * 100, 1) if prev and prev.revenue and y.revenue else None,
        gross_margin_pct=_pct(y.gross_profit, y.revenue),
        operating_margin_pct=_pct(y.operating_income, y.revenue),
        net_margin_pct=_pct(y.net_income, y.revenue),
        rnd_pct_revenue=_pct(y.rnd, y.revenue),
        fcf=round(fcf, 1) if fcf is not None else None,
        fcf_margin_pct=_pct(fcf, y.revenue),
        roe_pct=_pct(y.net_income, y.equity) if y.equity and y.equity > 0 else None,
        current_ratio=round(y.current_assets / y.current_liabilities, 2) if y.current_assets and y.current_liabilities else None,
        debt_to_equity=round(y.total_debt / y.equity, 2) if y.total_debt is not None and y.equity and y.equity > 0 else None,
        net_cash=round(y.cash - y.total_debt, 1) if y.cash is not None and y.total_debt is not None else None,
        eps_diluted=y.eps_diluted,
        sources=[f"SEC 10-K XBRL, fiscal year ended {y.period_end}"],
    )
    try:
        p = prices.price_summary(ticker)
    except KeyError:
        p = None
    if p:
        shares = sec.shares_outstanding(ticker) or y.diluted_shares
        m.price, m.price_date = p["last_close"], p["last_date"]
        m.return_1y_pct, m.volatility_1y_pct = p["return_1y_pct"], p["volatility_1y_pct"]
        if shares:
            m.market_cap = round(p["last_close"] * shares, 1)
            ev = m.market_cap - (m.net_cash or 0)
            m.ev_to_revenue = round(ev / y.revenue, 2) if y.revenue else None
            m.fcf_yield_pct = _pct(fcf, m.market_cap)
        if y.eps_diluted and y.eps_diluted > 0:
            m.pe_ratio = round(p["last_close"] / y.eps_diluted, 1)
        m.sources.append(f"Daily close {p['last_date']} (Yahoo Finance)")
    return m


def get_history(ticker: str) -> HistoryStats:
    _, ys = sec.fiscal_years(ticker, n=6)
    gm = [_pct(y.gross_profit, y.revenue) for y in ys]
    om = [_pct(y.operating_income, y.revenue) for y in ys]
    fm = [_pct(y.operating_cash_flow - y.capex, y.revenue)
          if y.operating_cash_flow is not None and y.capex is not None else None for y in ys]

    def avg(vals: list[float | None], k: int) -> float | None:
        v = [x for x in vals[-k:] if x is not None]
        return round(mean(v), 1) if len(v) == k else None

    h = HistoryStats(
        ticker=ticker, years=[y.fiscal_year for y in ys],
        revenue_cagr_3y_pct=_cagr(ys[-4].revenue, ys[-1].revenue, 3) if len(ys) >= 4 else None,
        revenue_cagr_5y_pct=_cagr(ys[-6].revenue, ys[-1].revenue, 5) if len(ys) >= 6 else None,
        gross_margin_avg_3y=avg(gm, 3), gross_margin_avg_5y=avg(gm, 5),
        operating_margin_avg_3y=avg(om, 3), operating_margin_avg_5y=avg(om, 5),
        fcf_margin_avg_3y=avg(fm, 3), latest_revenue=ys[-1].revenue,
    )
    if h.operating_margin_avg_5y is not None and om[-1] is not None:
        h.operating_margin_latest_vs_5y_pp = round(om[-1] - h.operating_margin_avg_5y, 1)
    return h


def run_dcf(m: CompanyMetrics, h: HistoryStats | None, *, discount_rate: float = 0.09,
            terminal_growth: float = 0.03, years: int = 5) -> Valuation:
    """Two-stage FCF DCF with rule-based assumptions (the LLM never sets them):
    - base FCF = latest revenue x 3-year average FCF margin, so one unusual year
      (a legal settlement, a capex spike) does not drive the whole valuation;
    - growth starts at the 3-year revenue CAGR, capped to [-5%, 20%], and fades
      linearly to terminal growth."""
    v = Valuation(ticker=m.ticker)
    base, base_note = m.fcf, "latest-year FCF"
    if h and h.fcf_margin_avg_3y is not None and m.revenue:
        base, base_note = m.revenue * h.fcf_margin_avg_3y / 100, "revenue x 3-year average FCF margin"
    if not base or base <= 0 or not m.market_cap or not m.price:
        v.notes.append("DCF skipped: needs positive normalised free cash flow and a market price")
        return v
    g0 = (h.revenue_cagr_3y_pct / 100) if h and h.revenue_cagr_3y_pct is not None else 0.05
    g0 = max(-0.05, min(0.20, g0))
    shares = m.market_cap / m.price
    net_cash = m.net_cash or 0

    def value_per_share(r: float) -> float:
        fcf, pv = base, 0.0
        for t in range(1, years + 1):
            g = g0 + (terminal_growth - g0) * (t - 1) / (years - 1)
            fcf *= 1 + g
            pv += fcf / (1 + r) ** t
        tv = fcf * (1 + terminal_growth) / (r - terminal_growth)
        return (pv + tv / (1 + r) ** years + net_cash) / shares

    equity = value_per_share(discount_rate) * shares
    # Reverse DCF: the annual return an investor earns at today's price if the
    # growth path comes true (value falls as r rises, so bisect).
    lo, hi = terminal_growth + 0.002, 0.40
    if value_per_share(hi) <= m.price <= value_per_share(lo):
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if value_per_share(mid) > m.price else (lo, mid)
        v.implied_return_pct = round((lo + hi) / 2 * 100, 1)
    v.base_fcf = round(base, 1)
    v.dcf_value_per_share = round(equity / shares, 2)
    v.dcf_upside_pct = round((v.dcf_value_per_share / m.price - 1) * 100, 1)
    v.assumptions = {"start_growth_pct": round(g0 * 100, 1), "discount_rate_pct": round(discount_rate * 100, 2),
                     "terminal_growth_pct": round(terminal_growth * 100, 2), "years": years}
    v.notes.append(f"DCF base: {base_note}")
    if g0 >= 0.20:
        v.notes.append("Growth capped at 20%, so the DCF is conservative for fast growers")
    return v


def peer_multiples(target: CompanyMetrics, peers: list[CompanyMetrics], v: Valuation) -> Valuation:
    pes = [p.pe_ratio for p in peers if p.pe_ratio and 0 < p.pe_ratio < 150]
    evs = [p.ev_to_revenue for p in peers if p.ev_to_revenue and p.ev_to_revenue > 0]
    if pes:
        v.peer_median_pe = round(median(pes), 1)
        if target.pe_ratio:
            v.pe_premium_vs_peers_pct = round((target.pe_ratio / v.peer_median_pe - 1) * 100, 1)
    if evs:
        v.peer_median_ev_to_revenue = round(median(evs), 2)
        if target.ev_to_revenue:
            v.ev_rev_premium_vs_peers_pct = round((target.ev_to_revenue / v.peer_median_ev_to_revenue - 1) * 100, 1)
    if not pes and not evs:
        v.notes.append("No usable peer multiples")
    return v


__all__ = ["FiscalYear", "get_company_metrics", "get_history", "run_dcf", "peer_multiples"]
