"""Price snapshot (offline) or Yahoo Finance chart API (live)."""
from __future__ import annotations

import json
import math
import statistics
from datetime import datetime, timezone
from functools import lru_cache

from .. import config
from .http import get_json


@lru_cache(maxsize=1)
def _snapshot() -> dict:
    return json.loads((config.SNAPSHOT_DIR / "prices_summary.json").read_text())


def price_summary(ticker: str) -> dict:
    ticker = ticker.upper()
    if config.DATA_MODE != "live":
        t = _snapshot()["tickers"]
        if ticker not in t:
            raise KeyError(f"No price snapshot for {ticker}")
        return t[ticker]
    j = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=6y&interval=1d")
    res = j["chart"]["result"][0]
    q = res["indicators"]
    adj_raw = (q.get("adjclose") or [{}])[0].get("adjclose") or q["quote"][0]["close"]
    rows = [(ts, c, a) for ts, c, a in zip(res["timestamp"], q["quote"][0]["close"], adj_raw) if c and a]
    ts, close, adj = zip(*rows)

    def ret(days: int) -> float:
        n = min(len(adj) - 1, days)
        return round((adj[-1] / adj[-1 - n] - 1) * 100, 1)

    lr = [math.log(adj[i] / adj[i - 1]) for i in range(max(1, len(adj) - 252), len(adj))]
    return {"currency": res["meta"].get("currency"),
            "last_date": datetime.fromtimestamp(ts[-1], timezone.utc).date().isoformat(),
            "last_close": round(close[-1], 2), "return_1y_pct": ret(252), "return_3y_pct": ret(756),
            "return_5y_pct": ret(1260), "high_52w": round(max(close[-252:]), 2),
            "low_52w": round(min(close[-252:]), 2),
            "volatility_1y_pct": round(statistics.stdev(lr) * math.sqrt(252) * 100, 1)}
