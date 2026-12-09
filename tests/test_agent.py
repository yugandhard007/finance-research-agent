import asyncio

from finagent import agent, memory, writer
from finagent.executor import execute
from finagent.models import MemoDraft, TaskStatus
from finagent.planner import build_tasks, make_plan


def test_rules_planner_adds_peers_for_single_company():
    p = make_plan("Is Apple expensive?", use_llm=False)
    assert p.focus_tickers == ["AAPL"] and len(p.peer_tickers) >= 3


def test_meta_word_boundary():
    assert make_plan("Improve metadata pipelines at Apple", use_llm=False).focus_tickers == ["AAPL"]


def test_valuation_waits_for_its_inputs():
    tasks = build_tasks(["NVDA"], ["AMD"], True)
    val = next(t for t in tasks if t.kind == "valuation")
    kinds = {t.id: t.kind for t in tasks}
    assert {kinds[d] for d in val.depends_on} == {"fundamentals", "history"}


def test_failed_peer_is_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(agent.config, "MEMORY_DB", tmp_path / "m.sqlite")
    plan = make_plan("Analyze NVIDIA", use_llm=False)
    bad = plan.peer_tickers[0]
    # Simulate a data outage for one peer.
    from finagent import executor
    real = executor.get_company_metrics
    monkeypatch.setattr(executor, "get_company_metrics",
                        lambda t: (_ for _ in ()).throw(KeyError("outage")) if t == bad else real(t))
    ctx = asyncio.run(execute(plan))
    assert any(t.status == TaskStatus.FAILED for t in plan.sub_tasks)
    assert "NVDA" in ctx.valuations  # valuation still ran with the remaining peers
    new = agent._repair_plan(plan, [bad])
    assert new and bad not in new.peer_tickers and len(new.peer_tickers) == len(plan.peer_tickers)


def test_memory_reports_changes(tmp_path):
    from finagent.scoring import score
    from finagent.tools.fundamentals import get_company_metrics
    mem = memory.Memory(tmp_path / "m.sqlite")
    m = get_company_metrics("KO")
    s = score(m, None, None)
    assert "first time" in mem.diff(m, s)[0]
    mem.save(m.model_copy(update={"price": m.price * 0.8, "fiscal_year": m.fiscal_year - 1}), s)
    d = " ".join(mem.diff(m, s))
    assert "new 10-K" in d and "price" in d


def test_llm_writer_repairs_invented_numbers(monkeypatch):
    calls = []

    def fake_parse(system, user, schema, **kw):
        calls.append(user)
        num = "99.9%" if len(calls) == 1 else "71.1%"
        return MemoDraft(title="t", executive_summary=f"NVDA gross margin {num}.", growth_and_profitability="",
                         valuation_view="", balance_sheet_and_risks="", what_changed="", conclusion=""), {}

    monkeypatch.setattr(writer.llm, "parse", fake_parse)
    r = agent.research_sync("Analyze NVIDIA", use_llm=False, remember=False)
    memo, g, who, _ = writer.write("q", ["NVDA"], r.metrics, r.history, r.valuations, r.scorecards,
                                   r.validation, [], use_llm=True)
    assert len(calls) == 2 and "99.9%" in calls[1]
    assert g["ungrounded"] == [] and g.get("repaired")


def test_end_to_end_offline():
    r = agent.research_sync("Compare Coca-Cola with PepsiCo", use_llm=False, remember=False)
    assert set(r.plan.focus_tickers) == {"KO", "PEP"}
    assert r.validation.errors == [] and r.grounding["grounded_rate"] == 1.0


def test_live_mode_accepts_tickers_outside_the_snapshot(monkeypatch):
    from finagent import config
    monkeypatch.setattr(config, "DATA_MODE", "live")
    p = make_plan("Analyze NFLX and its FCF", use_llm=False)
    assert p.focus_tickers == ["NFLX"]
