"""Question -> research plan.

The LLM (when available) decides *what* to research: which companies, which
peers, whether valuation/history matter. Code turns that into a task graph, so
the graph is always well-formed and every ticker is checked against the data.
"""
from __future__ import annotations

import re

from pydantic import BaseModel, Field

from . import config, llm
from .models import ResearchPlan, SubTask
from .universe import COMPANIES, find_group, find_tickers, peers_of

PLANNER_SYSTEM = """You plan equity research on US-listed companies.
Return the companies the question is about (focus_tickers) and a comparison set (peer_tickers).
- Use ticker symbols. Only use tickers from this list: {universe}.
- If the question names one company and no comparison, add 3-4 close competitors as peers.
- If it names a sector but no company, put the sector's main companies in focus_tickers.
- If it names several companies to compare, they are all focus_tickers; peers may be empty.
- needs_valuation is false only when the question is clearly about operations alone."""


class PlanDraft(BaseModel):
    focus_tickers: list[str]
    peer_tickers: list[str] = Field(default_factory=list)
    needs_valuation: bool = True
    rationale: str


STOP = {"AI", "CEO", "CFO", "EPS", "FCF", "DCF", "ROE", "PE", "USA", "US", "GPU", "R", "D", "FY", "Q", "IPO", "ETF"}


def _rules_draft(question: str) -> PlanDraft:
    focus = find_tickers(question)
    if config.DATA_MODE == "live":  # any symbol written as $XYZ or XYZ in capitals
        extra = [t.lstrip("$") for t in re.findall(r"\$?\b[A-Z]{1,5}\b", question)]
        focus += [t for t in extra if t not in STOP and t not in focus]
    peers: list[str] = []
    if not focus:
        group = find_group(question)
        if group:
            focus = [t for t, c in COMPANIES.items() if c["group"] == group][:5]
    elif len(focus) == 1 and not re.search(r"\b(alone|only|standalone)\b", question.lower()):
        peers = peers_of(focus[0])
    needs_val = not re.search(r"\b(operations only|no valuation)\b", question.lower())
    return PlanDraft(focus_tickers=focus, peer_tickers=peers, needs_valuation=needs_val,
                     rationale="rule-based: tickers/aliases in the question, peer group from the universe")


def build_tasks(focus: list[str], peers: list[str], needs_valuation: bool) -> list[SubTask]:
    tasks: list[SubTask] = []
    fund_ids: dict[str, int] = {}
    hist_ids: dict[str, int] = {}
    for tk in focus + peers:
        tasks.append(SubTask(id=len(tasks) + 1, kind="fundamentals", tickers=[tk],
                             description=f"Latest 10-K metrics, price and multiples for {tk}"))
        fund_ids[tk] = tasks[-1].id
    for tk in focus:
        tasks.append(SubTask(id=len(tasks) + 1, kind="history", tickers=[tk],
                             description=f"5-year revenue CAGR and margin averages for {tk}"))
        hist_ids[tk] = tasks[-1].id
    if needs_valuation:
        for tk in focus:
            deps = [fund_ids[tk], hist_ids[tk]] + [fund_ids[p] for p in peers + focus if p != tk]
            tasks.append(SubTask(id=len(tasks) + 1, kind="valuation", tickers=[tk], depends_on=deps,
                                 description=f"DCF and peer multiples for {tk}"))
    return tasks


def make_plan(question: str, *, use_llm: bool | None = None) -> ResearchPlan:
    use_llm = config.llm_available() if use_llm is None else use_llm
    planner = "rules"
    draft = None
    if use_llm:
        try:
            universe = ", ".join(COMPANIES) if config.DATA_MODE != "live" else "any US-listed ticker"
            draft, _ = llm.parse(PLANNER_SYSTEM.format(universe=universe), question, PlanDraft,
                                 max_tokens=4000)
            planner = f"llm:{config.MODEL}"
        except Exception as e:  # noqa: BLE001 - any failure falls back to rules
            print(f"[planner] LLM planning failed ({type(e).__name__}: {e}); using rules")
    if draft is None:
        draft = _rules_draft(question)
    valid = set(COMPANIES) if config.DATA_MODE != "live" else None
    clean = lambda xs: [t.upper() for t in dict.fromkeys(xs) if valid is None or t.upper() in valid]  # noqa: E731
    focus = clean(draft.focus_tickers)
    peers = [p for p in clean(draft.peer_tickers) if p not in focus]
    return ResearchPlan(question=question, focus_tickers=focus, peer_tickers=peers,
                        sub_tasks=build_tasks(focus, peers, draft.needs_valuation), planner=planner)
