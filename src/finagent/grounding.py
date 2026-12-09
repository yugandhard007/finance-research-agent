"""Check that every number in the memo traces back to a computed fact.

The writer may round (e.g. 215,938 $M -> "$215.9B", 65.5% -> "66%"), so a memo
number is grounded if some fact, scaled to the memo's unit and rounded to the
memo's shown precision, equals it. Years and small integers used as counts are ignored.
"""
from __future__ import annotations

import re

NUM = re.compile(r"(?<![\w.])[-−]?\$?\d[\d,]*(?:\.\d+)?\s*(?:%|x|×|pp|bn|billion|B|million|M|trillion|T)?(?![\w])")
SCALES = {"": 1, "%": 1, "x": 1, "×": 1, "pp": 1, "M": 1, "million": 1,
          "B": 1e3, "bn": 1e3, "billion": 1e3, "T": 1e6, "trillion": 1e6}


PCT_KEYS = ("_pct", "_avg_3y", "_avg_5y", "_pp", "growth_pct")
RATIO_KEYS = ("pe_ratio", "ev_to_revenue", "debt_to_equity", "current_ratio", "peer_median_pe",
              "peer_median_ev_to_revenue")


def _kind(key: str) -> str:
    if key.endswith(PCT_KEYS) or key.startswith(("gross_margin_avg", "operating_margin_avg")):
        return "pct"
    if key in RATIO_KEYS:
        return "ratio"
    return "other"


def collect_facts(obj, out: list[float] | None = None, kinds: dict[str, list[float]] | None = None,
                  key: str = "") -> list[float]:
    """All numbers in a fact sheet. If `kinds` is given, also bucket them by the
    kind of field they came from (pct / ratio / other) so a memo "12.3%" is only
    matched against percentage fields."""
    out = [] if out is None else out
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.append(float(obj))
        if kinds is not None:
            kinds.setdefault(_kind(key), []).append(float(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            collect_facts(v, out, kinds, str(k))
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            collect_facts(v, out, kinds, key)
    return out


def _numbers_in_strings(obj, out: list[float]) -> None:
    """Numbers quoted inside text facts (validation warnings, screen reasons)."""
    if isinstance(obj, str):
        out += [v for _, v, _, _ in extract_numbers(obj)]
    elif isinstance(obj, dict):
        for v in obj.values():
            _numbers_in_strings(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _numbers_in_strings(v, out)


def extract_numbers(text: str) -> list[tuple[str, float, str, int]]:
    """(raw text, value, unit, decimals shown)."""
    found = []
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", text)  # ISO dates are not quantities
    for m in NUM.finditer(text):
        raw = m.group(0).strip()
        unit_m = re.search(r"(%|x|×|pp|bn|billion|B|million|M|trillion|T)$", raw)
        unit = unit_m.group(1) if unit_m else ""
        num_s = re.sub(r"[^\d.\-−]", "", raw[: unit_m.start()] if unit_m else raw).replace("−", "-")
        if not num_s or num_s in {"-", "."}:
            continue
        val = float(num_s)
        if unit == "" and (1900 <= abs(val) <= 2100 or abs(val) < 11 and float(val).is_integer()):
            continue  # years, and small counts like "3 peers" / "5-year"
        decimals = len(num_s.split(".")[1]) if "." in num_s else 0
        found.append((raw, val, unit, decimals))
    return found


def _matches(val: float, unit: str, decimals: int, facts: list[float]) -> bool:
    """A memo number matches a fact if the fact, shown at the memo's precision, gives the memo number."""
    scale = SCALES.get(unit, 1)
    candidates = [scale] if unit not in ("", "M", "million") else [1, 1e3, 1e6, 1e-3]
    half_ulp = 0.5 * 10 ** (-decimals)
    for sc in candidates:
        for f in facts:
            if abs(f / sc - val) <= half_ulp + 1e-9:
                return True
    return False


def _pools(facts_obj) -> dict[str, list[float]]:
    kinds: dict[str, list[float]] = {}
    every = collect_facts(facts_obj, kinds=kinds)
    _numbers_in_strings(facts_obj, kinds.setdefault("text", []))
    text = kinds.get("text", [])
    pools = {
        "%": kinds.get("pct", []) + text, "pp": kinds.get("pct", []) + text,
        "x": kinds.get("ratio", []) + text, "×": kinds.get("ratio", []) + text,
        "*": every + text,
    }
    return {u: p + [abs(f) for f in p if f < 0] for u, p in pools.items()}  # "fell 0.5%" for -0.5


def _ticker_subtrees(facts_obj) -> dict[str, dict]:
    """{ticker: {section: facts}} for fact sheets keyed section -> ticker -> fields."""
    out: dict[str, dict] = {}
    if isinstance(facts_obj, dict):
        for section, val in facts_obj.items():
            if isinstance(val, dict):
                for tk, sub in val.items():
                    if isinstance(tk, str) and tk.isupper() and 1 <= len(tk) <= 5:
                        out.setdefault(tk, {})[section] = sub
    return out


def check(text: str, facts_obj) -> dict:
    """Ground every number in `text`. In a sentence that names tickers, a number must
    match a fact of one of those tickers (or a shared fact such as a peer median);
    elsewhere it may match any fact of the right kind."""
    global_pools = _pools(facts_obj)
    per_tk = {tk: _pools(sub) for tk, sub in _ticker_subtrees(facts_obj).items()}
    shared = {k: v for k, v in facts_obj.items() if k not in ("metrics", "history", "valuation", "screen")} \
        if isinstance(facts_obj, dict) else {}
    shared_pools = _pools(shared)
    total, ungrounded = 0, []
    for sentence in re.split(r"(?<=[.;!?])\s+|\n", text):
        named = [tk for tk in per_tk if re.search(rf"(?<![A-Za-z]){tk}(?![A-Za-z])", sentence)]
        for raw, val, unit, dec in extract_numbers(sentence):
            total += 1
            key = unit if unit in ("%", "pp", "x", "×") else "*"
            if named:
                pool = [f for tk in named for f in per_tk[tk][key]] + shared_pools[key]
                # peer medians and the like sit under the focus ticker's valuation block
            else:
                pool = global_pools[key]
            if not _matches(abs(val), unit, dec, pool):
                ungrounded.append(raw)
    return {"numbers_checked": total, "ungrounded": ungrounded,
            "grounded_rate": round(1 - len(ungrounded) / total, 3) if total else 1.0}
