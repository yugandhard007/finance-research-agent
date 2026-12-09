"""Orchestrator: plan -> (human gate) -> execute in waves -> validate -> self-correct
-> score -> remember -> write -> ground."""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from . import config
from .executor import execute
from .memory import Memory
from .models import ResearchPlan, ResearchReport, TaskStatus
from .planner import build_tasks, make_plan
from .scoring import score
from .universe import peers_of
from .validator import validate
from .writer import write

MAX_REPAIRS = 1


def _repair_plan(plan: ResearchPlan, missing: list[str]) -> ResearchPlan | None:
    """Swap peers whose data is missing for other members of the same group."""
    peers = [p for p in plan.peer_tickers if p not in missing]
    if not plan.focus_tickers:
        return None
    for cand in peers_of(plan.focus_tickers[0], k=10):
        if len(peers) >= len(plan.peer_tickers):
            break
        if cand not in peers and cand not in missing and cand not in plan.focus_tickers:
            peers.append(cand)
    if peers == plan.peer_tickers:
        return None
    needs_val = any(t.kind == "valuation" for t in plan.sub_tasks)
    return plan.model_copy(update={"peer_tickers": peers,
                                   "sub_tasks": build_tasks(plan.focus_tickers, peers, needs_val)})


async def research(question: str, *, approve_plan: Callable[[ResearchPlan], ResearchPlan | None] | None = None,
                   use_llm: bool | None = None, remember: bool = True) -> ResearchReport:
    t0 = time.perf_counter()
    plan = make_plan(question, use_llm=use_llm)
    if approve_plan:
        plan = approve_plan(plan)
        if plan is None:
            raise SystemExit("Plan rejected by analyst")
    if not plan.focus_tickers:
        raise ValueError("Could not find a company in the question. Name a company or ticker.")

    ctx = await execute(plan)
    validation = validate(plan, ctx.metrics, ctx.history)
    for _ in range(MAX_REPAIRS):
        failed_peers = [t.tickers[0] for t in plan.sub_tasks
                        if t.status == TaskStatus.FAILED and t.tickers[0] in plan.peer_tickers]
        if not failed_peers:
            break
        new_plan = _repair_plan(plan, failed_peers)
        if not new_plan:
            break
        plan = new_plan
        ctx = await execute(plan, ctx)  # results already fetched stay in ctx
        validation = validate(plan, ctx.metrics, ctx.history)

    scores = {t: score(ctx.metrics[t], ctx.history.get(t), ctx.valuations.get(t))
              for t in plan.focus_tickers if t in ctx.metrics}
    changes: list[str] = []
    mem = Memory(config.MEMORY_DB) if remember else None
    if mem:
        for t, s in scores.items():
            changes += mem.diff(ctx.metrics[t], s)
    memo, g, writer, usage = write(question, plan.focus_tickers, ctx.metrics, ctx.history, ctx.valuations,
                                   scores, validation, changes, use_llm=use_llm)
    if mem:
        for t, s in scores.items():
            mem.save(ctx.metrics[t], s)
    return ResearchReport(
        question=question, plan=plan, metrics=ctx.metrics, history=ctx.history, valuations=ctx.valuations,
        scorecards=scores, validation=validation, memo=memo, grounding={**g, "usage": usage, "trace": ctx.trace,
                                                                        "task_errors": ctx.errors},
        changes_since_last_run=changes, writer=writer,
        data_as_of={t: f"10-K FY{m.fiscal_year} ({m.period_end}); price {m.price_date}" for t, m in ctx.metrics.items()},
        run_seconds=round(time.perf_counter() - t0, 3))


def research_sync(question: str, **kw) -> ResearchReport:
    return asyncio.run(research(question, **kw))
