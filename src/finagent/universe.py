"""Companies the snapshot covers, their aliases and peer groups.

Live mode works for any US filer with a ticker in SEC's ticker map; the peer
groups below are what the planner uses to add a comparison set on its own.
"""
from __future__ import annotations

import re

COMPANIES: dict[str, dict] = {
    "AAPL": {"name": "Apple", "aliases": ["apple"], "group": "megacap_platforms"},
    "MSFT": {"name": "Microsoft", "aliases": ["microsoft"], "group": "megacap_platforms"},
    "GOOGL": {"name": "Alphabet", "aliases": ["alphabet", "google"], "group": "megacap_platforms"},
    "AMZN": {"name": "Amazon", "aliases": ["amazon"], "group": "megacap_platforms"},
    "META": {"name": "Meta Platforms", "aliases": ["meta", "facebook"], "group": "megacap_platforms"},
    "NVDA": {"name": "NVIDIA", "aliases": ["nvidia"], "group": "semiconductors"},
    "AMD": {"name": "AMD", "aliases": ["amd", "advanced micro devices"], "group": "semiconductors"},
    "INTC": {"name": "Intel", "aliases": ["intel"], "group": "semiconductors"},
    "AVGO": {"name": "Broadcom", "aliases": ["broadcom"], "group": "semiconductors"},
    "QCOM": {"name": "Qualcomm", "aliases": ["qualcomm"], "group": "semiconductors"},
    "TXN": {"name": "Texas Instruments", "aliases": ["texas instruments"], "group": "semiconductors"},
    "MU": {"name": "Micron", "aliases": ["micron"], "group": "semiconductors"},
    "ORCL": {"name": "Oracle", "aliases": ["oracle"], "group": "enterprise_software"},
    "CRM": {"name": "Salesforce", "aliases": ["salesforce"], "group": "enterprise_software"},
    "ADBE": {"name": "Adobe", "aliases": ["adobe"], "group": "enterprise_software"},
    "KO": {"name": "Coca-Cola", "aliases": ["coca-cola", "coca cola", "coke"], "group": "beverages"},
    "PEP": {"name": "PepsiCo", "aliases": ["pepsico", "pepsi"], "group": "beverages"},
    "TSLA": {"name": "Tesla", "aliases": ["tesla"], "group": "autos"},
}

SECTOR_ETF = {"semiconductors": "SMH", "megacap_platforms": "QQQ", "enterprise_software": "XLK",
              "beverages": "XLP", "autos": "SPY"}

GROUP_WORDS = {
    "semiconductors": ["chip", "semiconductor", "gpu", "ai chip"],
    "megacap_platforms": ["big tech", "megacap", "hyperscaler"],
    "enterprise_software": ["software", "saas"],
    "beverages": ["beverage", "soft drink", "consumer staples"],
}


def peers_of(ticker: str, k: int = 4) -> list[str]:
    group = COMPANIES.get(ticker, {}).get("group")
    return [t for t, c in COMPANIES.items() if c["group"] == group and t != ticker][:k]


def find_tickers(text: str) -> list[str]:
    """Tickers named in free text, by symbol or company name, in order of appearance."""
    hits: list[tuple[int, str]] = []
    low = text.lower()
    for t, c in COMPANIES.items():
        pos = [m.start() for m in re.finditer(rf"(?<![A-Za-z$]){re.escape(t)}(?![A-Za-z])", text)]
        pos += [m.start() for m in re.finditer(r"\$" + re.escape(t) + r"\b", text)]
        for a in c["aliases"]:
            # "meta" and "amd" must be whole words; avoid "metadata", "amdahl".
            pos += [m.start() for m in re.finditer(rf"\b{re.escape(a)}\b", low)]
        if pos:
            hits.append((min(pos), t))
    return [t for _, t in sorted(hits)]


def find_group(text: str) -> str | None:
    low = text.lower()
    for g, words in GROUP_WORDS.items():
        if any(w in low for w in words):
            return g
    return None
