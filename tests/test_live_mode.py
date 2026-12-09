"""Live mode is exercised against recorded API shapes (no network in CI)."""
from finagent import config
from finagent.tools import sec


def test_live_parser_matches_snapshot(monkeypatch):
    snap = sec._snapshot()["companies"]["AAPL"]
    raw = {"entityName": snap["name"],
           "facts": {"us-gaap": {k: {"units": {u: [{**r, "form": "10-K"} for r in rows] + [
               {**rows[-1], "form": "10-Q", "val": 1}] for u, rows in units.items()}}
               for k, units in snap["facts"].items()},
               "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": snap["shares_outstanding"]}}}}}

    def fake_get_json(url, **kw):
        if url.endswith("company_tickers.json"):
            return {"0": {"ticker": "AAPL", "cik_str": 320193}}
        assert "CIK0000320193" in url
        return raw

    monkeypatch.setattr(sec, "get_json", fake_get_json)
    sec._ticker_map.cache_clear()
    offline = sec.fiscal_years("AAPL")
    monkeypatch.setattr(config, "DATA_MODE", "live")
    live = sec.fiscal_years("AAPL")
    assert live == offline  # 10-Q rows are filtered out, same fiscal years come back
