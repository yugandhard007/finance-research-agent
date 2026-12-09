"""Run the plan in dependency waves. Independent tasks in a wave run concurrently;
each task gets a timeout and retries, and a failure never crashes the run."""
from __future__ import annotations

import asyncio
import random
import time

from . import config
from .models import ResearchPlan, SubTask, TaskStatus
from .tools.fundamentals import get_company_metrics, get_history, peer_multiples, run_dcf

TASK_TIMEOUT_S = 60
RETRIES = 2


class Context:
    def __init__(self) -> None:
        self.metrics = {}
        self.history = {}
        self.valuations = {}
        self.errors: dict[int, str] = {}
        self.trace: list[dict] = []


def _run(task: SubTask, ctx: Context, plan: ResearchPlan) -> None:
    tk = task.tickers[0]
    if task.kind == "fundamentals":
        ctx.metrics[tk] = get_company_metrics(tk)
    elif task.kind == "history":
        ctx.history[tk] = get_history(tk)
    elif task.kind == "valuation":
        v = run_dcf(ctx.metrics[tk], ctx.history.get(tk), discount_rate=config.DISCOUNT_RATE,
                     terminal_growth=config.TERMINAL_GROWTH)
        comps = [ctx.metrics[p] for p in plan.peer_tickers + plan.focus_tickers if p != tk and p in ctx.metrics]
        ctx.valuations[tk] = peer_multiples(ctx.metrics[tk], comps, v)
    else:
        raise ValueError(f"unknown task kind {task.kind}")


def _retryable(e: Exception) -> bool:
    return not isinstance(e, (KeyError, ValueError))  # missing data will not appear on retry


async def _run_with_retries(task: SubTask, ctx: Context, plan: ResearchPlan) -> None:
    task.status = TaskStatus.RUNNING
    t0 = time.perf_counter()
    for attempt in range(RETRIES + 1):
        try:
            await asyncio.wait_for(asyncio.to_thread(_run, task, ctx, plan), TASK_TIMEOUT_S)
            task.status = TaskStatus.COMPLETED
            break
        except Exception as e:  # noqa: BLE001
            if attempt == RETRIES or not _retryable(e):
                task.status = TaskStatus.FAILED
                ctx.errors[task.id] = f"{type(e).__name__}: {e}"
                break
            await asyncio.sleep(0.5 * 2 ** attempt + random.uniform(0, 0.2))
    ctx.trace.append({"task": task.id, "kind": task.kind, "tickers": task.tickers,
                      "status": task.status.value, "ms": round((time.perf_counter() - t0) * 1000, 1)})


async def execute(plan: ResearchPlan, ctx: Context | None = None) -> Context:
    ctx = ctx or Context()
    by_id = {t.id: t for t in plan.sub_tasks}
    wave = 0
    while True:
        pending = [t for t in plan.sub_tasks if t.status == TaskStatus.PENDING]
        if not pending:
            break
        ready = [t for t in pending if all(by_id[d].status == TaskStatus.COMPLETED for d in t.depends_on)]
        # A task whose dependency failed can still run if its own inputs exist
        # (e.g. valuation with one peer missing); otherwise it is marked failed.
        blocked = [t for t in pending if t not in ready
                   and all(by_id[d].status in (TaskStatus.COMPLETED, TaskStatus.FAILED) for d in t.depends_on)]
        for t in blocked:
            if t.kind == "valuation" and t.tickers[0] in ctx.metrics:
                ready.append(t)
            else:
                t.status = TaskStatus.FAILED
                ctx.errors[t.id] = "dependency failed"
        if not ready:
            if blocked:
                continue
            break
        wave += 1
        await asyncio.gather(*[_run_with_retries(t, ctx, plan) for t in ready])
        for entry in ctx.trace:
            entry.setdefault("wave", wave)
    return ctx
