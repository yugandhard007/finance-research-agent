"""Rebuild data/snapshots/ from the live SEC and Yahoo Finance APIs.

    SEC_USER_AGENT="Your Name you@example.com" python scripts/refresh_snapshot.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["FINAGENT_DATA_MODE"] = "live"

from finagent.tools import prices, sec  # noqa: E402
from finagent.universe import COMPANIES, SECTOR_ETF  # noqa: E402



def main() -> None:
    out = ROOT / "data" / "snapshots"
    now = datetime.now(timezone.utc).isoformat()
    concepts = {c for cs in list(sec.FLOW.values()) + list(sec.INSTANT.values()) for c in cs}
    concepts |= set(sec.DEBT_PARTS) | {"LongTermDebt", "EarningsPerShareDiluted",
                                       "WeightedAverageNumberOfDilutedSharesOutstanding"}
    companies = {}
    for t in COMPANIES:
        raw = sec.company_facts(t)
        facts = {k: {u: [{f: r[f] for f in ("start", "end", "val", "filed") if f in r} for r in rows]
                     for u, rows in units.items()} for k, units in raw["facts"].items() if k in concepts}
        companies[t] = {**raw, "facts": facts}
        time.sleep(0.15)  # SEC fair-access: stay well under 10 requests/second
    (out / "sec_annual_10k.json").write_text(json.dumps(
        {"source": "SEC EDGAR XBRL companyfacts API", "fetched_at": now, "companies": companies},
        separators=(",", ":")))
    tick = list(COMPANIES) + sorted(set(SECTOR_ETF.values()))
    (out / "prices_summary.json").write_text(json.dumps(
        {"source": "Yahoo Finance chart API (daily, adjusted close)", "fetched_at": now,
         "tickers": {t: prices.price_summary(t) for t in tick}}, indent=1))
    print(f"Snapshot refreshed for {len(companies)} companies")


if __name__ == "__main__":
    main()
