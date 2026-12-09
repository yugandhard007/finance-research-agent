"""SEC EDGAR XBRL facts -> clean fiscal years.

Two traps this module handles (both bite naive pipelines):
1. The `fy` field on an XBRL fact is the fiscal year of the *filing*, not of
   the period. A 10-K for FY2026 also restates FY2024 and FY2025 with fy=2026.
   We key every value by its period end date instead.
2. Companies use different fiscal calendars (Apple ends in September, NVIDIA
   in late January, Microsoft in June). We label a fiscal year by the calendar
   year its period ends in, the convention the companies use themselves, and
   expose the end month so comparisons can flag calendar mismatches.
"""
from __future__ import annotations

import json
from datetime import date
from functools import lru_cache

from .. import config
from ..models import FiscalYear
from .http import get_json

FLOW = {  # duration facts (income / cash-flow statement): first concept found wins
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"],
    "gross_profit": ["GrossProfit"],
    "cost_of_revenue": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
    "operating_income": ["OperatingIncomeLoss"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "rnd": ["ResearchAndDevelopmentExpense"],
    "operating_cash_flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
}
INSTANT = {  # balance-sheet facts
    "total_assets": ["Assets"],
    "total_liabilities": ["Liabilities"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "current_assets": ["AssetsCurrent"],
    "current_liabilities": ["LiabilitiesCurrent"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue"],
}
DEBT_PARTS = ["LongTermDebtNoncurrent", "LongTermDebtCurrent", "LongTermDebtAndCapitalLeaseObligations",
              "LongTermDebtAndCapitalLeaseObligationsCurrent", "CommercialPaper", "ShortTermBorrowings"]


def _d(s: str) -> date:
    return date.fromisoformat(s)


def fiscal_label(period_end: str) -> int:
    d = _d(period_end)
    # 52/53-week years that end in the first days of January belong to the prior year.
    return d.year - 1 if d.month == 1 and d.day <= 7 else d.year


@lru_cache(maxsize=1)
def _snapshot() -> dict:
    return json.loads((config.SNAPSHOT_DIR / "sec_annual_10k.json").read_text())


@lru_cache(maxsize=1)
def _ticker_map() -> dict[str, int]:
    data = get_json("https://www.sec.gov/files/company_tickers.json", sec=True)
    return {row["ticker"].upper(): int(row["cik_str"]) for row in data.values()}


def company_facts(ticker: str) -> dict:
    """Raw facts in the snapshot's shape: {name, cik, facts{concept{unit:[...]}}, shares_outstanding}."""
    ticker = ticker.upper()
    if config.DATA_MODE != "live":
        companies = _snapshot()["companies"]
        if ticker not in companies:
            raise KeyError(f"{ticker} is not in the offline snapshot; use FINAGENT_DATA_MODE=live")
        return companies[ticker]
    cik = _ticker_map()[ticker]
    raw = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", sec=True)
    facts = {}
    for k, v in raw["facts"].get("us-gaap", {}).items():
        units = {u: [x for x in arr if x.get("form") == "10-K"] for u, arr in v["units"].items()}
        facts[k] = {u: a for u, a in units.items() if a}
    so = raw["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
    return {"cik": cik, "name": raw["entityName"], "facts": facts, "shares_outstanding": so[-4:]}


def _annual_series(facts: dict, concept: str, unit: str, duration: bool) -> dict[str, float]:
    """period_end -> value, keeping the most recently filed figure (restatements win)."""
    rows = facts.get(concept, {}).get(unit, [])
    best: dict[str, tuple[str, float]] = {}
    for r in rows:
        if duration:
            if "start" not in r:
                continue
            days = (_d(r["end"]) - _d(r["start"])).days
            if not 350 <= days <= 380:
                continue
        filed = r.get("filed", "")
        if r["end"] not in best or filed >= best[r["end"]][0]:
            best[r["end"]] = (filed, float(r["val"]))
    return {end: v for end, (_, v) in best.items()}


def _first(facts: dict, concepts: list[str], unit: str, duration: bool) -> dict[str, float]:
    merged: dict[str, float] = {}
    for c in concepts:  # earlier concepts take priority, later ones fill gaps
        for end, v in _annual_series(facts, c, unit, duration).items():
            merged.setdefault(end, v)
    return merged


def _total_debt(parts: dict[str, dict[str, float]], lt_total: dict[str, float], e: str) -> float | None:
    """Long-term debt incl. current portion, plus commercial paper / short-term borrowings.
    Filers tag debt differently (and switch tags between years), so try the common
    layouts in order. If none is tagged for the year, return None, never a partial sum."""
    g = lambda k: parts[k].get(e)  # noqa: E731
    if lt_total.get(e) is not None:
        lt = lt_total[e]
    elif g("LongTermDebtNoncurrent") is not None:
        lt = g("LongTermDebtNoncurrent") + (g("LongTermDebtCurrent") or 0)
    elif g("LongTermDebtAndCapitalLeaseObligations") is not None:
        lt = g("LongTermDebtAndCapitalLeaseObligations") + (g("LongTermDebtAndCapitalLeaseObligationsCurrent") or 0)
    else:
        return None
    short = (g("CommercialPaper") or 0) + (g("ShortTermBorrowings") or 0)
    return (lt + short) / 1e6


def fiscal_years(ticker: str, n: int = 6) -> tuple[str, list[FiscalYear]]:
    """Latest n fiscal years, oldest first, values in USD millions."""
    raw = company_facts(ticker)
    f = raw["facts"]
    flows = {k: _first(f, c, "USD", True) for k, c in FLOW.items()}
    inst = {k: _first(f, c, "USD", False) for k, c in INSTANT.items()}
    eps = _first(f, ["EarningsPerShareDiluted"], "USD/shares", True)
    shares = _first(f, ["WeightedAverageNumberOfDilutedSharesOutstanding"], "shares", True)
    debt_parts = {p: _annual_series(f, p, "USD", False) for p in DEBT_PARTS}
    lt_total = _annual_series(f, "LongTermDebt", "USD", False)

    ends = sorted(set(flows["revenue"]) | set(flows["net_income"]))
    # Collapse to one period end per fiscal label (guards against odd duplicate periods).
    by_label: dict[int, str] = {}
    for e in ends:
        by_label[fiscal_label(e)] = e
    years = []
    for label in sorted(by_label)[-n:]:
        e = by_label[label]
        m = lambda d: d.get(e) / 1e6 if d.get(e) is not None else None  # noqa: E731
        rev = m(flows["revenue"])
        gp = m(flows["gross_profit"])
        if gp is None and rev is not None and m(flows["cost_of_revenue"]) is not None:
            gp = rev - m(flows["cost_of_revenue"])
        debt = _total_debt(debt_parts, lt_total, e)
        years.append(FiscalYear(
            fiscal_year=label, period_end=e, revenue=rev, gross_profit=gp,
            operating_income=m(flows["operating_income"]), net_income=m(flows["net_income"]),
            eps_diluted=eps.get(e), rnd=m(flows["rnd"]),
            operating_cash_flow=m(flows["operating_cash_flow"]), capex=m(flows["capex"]),
            total_assets=m(inst["total_assets"]), total_liabilities=m(inst["total_liabilities"]),
            equity=m(inst["equity"]), current_assets=m(inst["current_assets"]),
            current_liabilities=m(inst["current_liabilities"]), cash=m(inst["cash"]),
            total_debt=debt, diluted_shares=shares[e] / 1e6 if shares.get(e) else None,
        ))
    return raw["name"], years


def shares_outstanding(ticker: str) -> float | None:
    """Latest cover-page share count, millions."""
    so = company_facts(ticker).get("shares_outstanding") or []
    if not so:
        return None
    return float(sorted(so, key=lambda r: r["end"])[-1]["val"]) / 1e6
