"""Episodic memory: every run's key metrics go to SQLite, so the next run can say
what changed since last time (new fiscal year, price move, signal flip)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .models import CompanyMetrics, Scorecard

TRACKED = ["fiscal_year", "revenue", "revenue_growth_pct", "operating_margin_pct", "fcf_margin_pct",
           "pe_ratio", "price", "debt_to_equity"]


class Memory:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS runs (ts TEXT, ticker TEXT, metrics TEXT, signal TEXT)")

    def last(self, ticker: str) -> tuple[dict, str] | None:
        row = self.db.execute("SELECT metrics, signal FROM runs WHERE ticker=? ORDER BY ts DESC LIMIT 1",
                              (ticker,)).fetchone()
        return (json.loads(row[0]), row[1]) if row else None

    def diff(self, m: CompanyMetrics, s: Scorecard) -> list[str]:
        prev = self.last(m.ticker)
        if not prev:
            return [f"{m.ticker}: first time researched"]
        pm, ps = prev
        out = []
        if pm.get("fiscal_year") != m.fiscal_year:
            out.append(f"{m.ticker}: new 10-K, FY{pm.get('fiscal_year')} -> FY{m.fiscal_year}")
        for k in TRACKED[1:]:
            a, b = pm.get(k), getattr(m, k)
            if a is None or b is None:
                continue
            if k == "price" and a and abs(b / a - 1) >= 0.05:
                out.append(f"{m.ticker}: price {a} -> {b} ({(b / a - 1) * 100:+.1f}%)")
            elif k != "price" and abs(b - a) >= max(0.5, abs(a) * 0.02):
                out.append(f"{m.ticker}: {k} {a} -> {b}")
        if ps != s.signal:
            out.append(f"{m.ticker}: screen signal {ps} -> {s.signal}")
        return out or [f"{m.ticker}: no material change since last run"]

    def save(self, m: CompanyMetrics, s: Scorecard) -> None:
        self.db.execute("INSERT INTO runs VALUES (?,?,?,?)",
                        (datetime.now(timezone.utc).isoformat(), m.ticker,
                         json.dumps({k: getattr(m, k) for k in TRACKED}), s.signal))
        self.db.commit()
