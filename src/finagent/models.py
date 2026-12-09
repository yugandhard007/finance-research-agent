"""Typed contracts passed between planner, tools, validator and writer."""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

TaskKind = Literal["fundamentals", "history", "valuation", "peer_compare", "price"]


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class SubTask(BaseModel):
    id: int
    kind: TaskKind
    tickers: list[str]
    description: str
    depends_on: list[int] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING


class ResearchPlan(BaseModel):
    question: str
    focus_tickers: list[str] = Field(description="Companies the question is about")
    peer_tickers: list[str] = Field(default_factory=list, description="Comparison set added by the planner")
    sub_tasks: list[SubTask]
    planner: str = "rules"


class FiscalYear(BaseModel):
    """One fiscal year of reported 10-K numbers, USD millions unless noted."""
    fiscal_year: int
    period_end: str
    revenue: float | None = None
    gross_profit: float | None = None
    operating_income: float | None = None
    net_income: float | None = None
    eps_diluted: float | None = None
    rnd: float | None = None
    operating_cash_flow: float | None = None
    capex: float | None = None
    total_assets: float | None = None
    total_liabilities: float | None = None
    equity: float | None = None
    current_assets: float | None = None
    current_liabilities: float | None = None
    cash: float | None = None
    total_debt: float | None = None
    diluted_shares: float | None = None  # millions


class CompanyMetrics(BaseModel):
    ticker: str
    name: str
    fiscal_year: int
    period_end: str
    fiscal_year_end_month: int
    revenue: float | None = None
    revenue_growth_pct: float | None = None
    gross_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    net_margin_pct: float | None = None
    rnd_pct_revenue: float | None = None
    fcf: float | None = None
    fcf_margin_pct: float | None = None
    roe_pct: float | None = None
    current_ratio: float | None = None
    debt_to_equity: float | None = None
    net_cash: float | None = None
    eps_diluted: float | None = None
    price: float | None = None
    price_date: str | None = None
    market_cap: float | None = None
    pe_ratio: float | None = None
    ev_to_revenue: float | None = None
    fcf_yield_pct: float | None = None
    return_1y_pct: float | None = None
    volatility_1y_pct: float | None = None
    sources: list[str] = Field(default_factory=list)


class HistoryStats(BaseModel):
    ticker: str
    years: list[int]
    revenue_cagr_3y_pct: float | None = None
    revenue_cagr_5y_pct: float | None = None
    gross_margin_avg_3y: float | None = None
    gross_margin_avg_5y: float | None = None
    operating_margin_avg_3y: float | None = None
    operating_margin_avg_5y: float | None = None
    operating_margin_latest_vs_5y_pp: float | None = None
    fcf_margin_avg_3y: float | None = None
    latest_revenue: float | None = None


class Valuation(BaseModel):
    ticker: str
    dcf_value_per_share: float | None = None
    dcf_upside_pct: float | None = None
    assumptions: dict[str, float] = Field(default_factory=dict)
    base_fcf: float | None = None
    implied_return_pct: float | None = None  # reverse DCF: discount rate at which value = price
    peer_median_pe: float | None = None
    pe_premium_vs_peers_pct: float | None = None
    peer_median_ev_to_revenue: float | None = None
    ev_rev_premium_vs_peers_pct: float | None = None
    notes: list[str] = Field(default_factory=list)


class ValidationResult(BaseModel):
    is_valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class Scorecard(BaseModel):
    ticker: str
    growth: int
    quality: int
    balance_sheet: int
    valuation: int
    total: int
    signal: Literal["Positive", "Neutral", "Negative"]
    reasons: list[str]


class MemoDraft(BaseModel):
    """What the LLM writer must return. Every number must come from FACTS."""
    title: str
    executive_summary: str
    growth_and_profitability: str
    valuation_view: str
    balance_sheet_and_risks: str
    what_changed: str
    conclusion: str


class ResearchReport(BaseModel):
    question: str
    plan: ResearchPlan
    metrics: dict[str, CompanyMetrics]
    history: dict[str, HistoryStats]
    valuations: dict[str, Valuation]
    scorecards: dict[str, Scorecard]
    validation: ValidationResult
    memo: MemoDraft
    grounding: dict
    changes_since_last_run: list[str] = Field(default_factory=list)
    writer: str = "template"
    data_as_of: dict[str, str] = Field(default_factory=dict)
    run_seconds: float = 0.0
