from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_DIR = Path(os.getenv("FINAGENT_SNAPSHOT_DIR", ROOT / "data" / "snapshots"))
MEMORY_DB = Path(os.getenv("FINAGENT_MEMORY_DB", ROOT / "output" / "memory.sqlite"))

# "snapshot" reads the committed SEC/price snapshot (reproducible, no network).
# "live" calls SEC EDGAR + Yahoo Finance (needs SEC_USER_AGENT, see .env.example).
DATA_MODE = os.getenv("FINAGENT_DATA_MODE", "snapshot")
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")

MODEL = os.getenv("FINAGENT_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("FINAGENT_EFFORT", "medium")


def llm_available() -> bool:
    """True when an Anthropic credential is configured. Otherwise the agent
    falls back to its deterministic planner and template memo writer."""
    if os.getenv("FINAGENT_OFFLINE") == "1":
        return False
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
                or os.getenv("ANTHROPIC_PROFILE"))

# DCF assumptions an analyst can override (CLI flags or env)
DISCOUNT_RATE = float(os.getenv("FINAGENT_DISCOUNT_RATE", "0.09"))
TERMINAL_GROWTH = float(os.getenv("FINAGENT_TERMINAL_GROWTH", "0.03"))
