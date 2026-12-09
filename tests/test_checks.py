from datetime import date

from finagent import grounding
from finagent.models import ResearchPlan
from finagent.tools.fundamentals import get_company_metrics
from finagent.validator import validate

TODAY = date(2026, 12, 9)


def _plan(*tks):
    return ResearchPlan(question="t", focus_tickers=list(tks), sub_tasks=[])


def test_clean_data_has_no_errors():
    m = get_company_metrics("AAPL")
    assert validate(_plan("AAPL"), {"AAPL": m}, today=TODAY).errors == []


def test_operating_above_gross_is_an_error():
    m = get_company_metrics("AAPL").model_copy(update={"operating_margin_pct": 60.0})
    assert any("above gross" in e for e in validate(_plan("AAPL"), {"AAPL": m}, today=TODAY).errors)


def test_fiscal_calendar_mismatch_is_warned():
    ms = {t: get_company_metrics(t) for t in ("AAPL", "NVDA")}
    w = validate(_plan("AAPL", "NVDA"), ms, today=TODAY).warnings
    assert any("different months" in x for x in w)


def test_missing_company_invalidates_run():
    res = validate(_plan("AAPL", "MSFT"), {"AAPL": get_company_metrics("AAPL")}, today=TODAY)
    assert not res.is_valid and any("MSFT" in g for g in res.gaps)


def test_grounding_accepts_rounding_and_rejects_invention():
    facts = {"metrics": {"NVDA": {"revenue": 215938.0, "gross_margin_pct": 71.1}}}
    assert grounding.check("NVDA revenue was $215.9B with a 71.1% gross margin.", facts)["ungrounded"] == []
    assert grounding.check("NVDA revenue was $216B.", facts)["ungrounded"] == []
    assert grounding.check("NVDA gross margin was 74.2%.", facts)["ungrounded"] == ["74.2%"]


def test_grounding_is_scoped_to_the_named_company():
    facts = {"metrics": {"AAA": {"gross_margin_pct": 40.0}, "BBB": {"gross_margin_pct": 55.0}}}
    assert grounding.check("AAA has a 55.0% gross margin.", facts)["ungrounded"] == ["55.0%"]
