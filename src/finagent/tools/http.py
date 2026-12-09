"""Small, dependency-free HTTP helper with retries, backoff and jitter."""
from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.request

from .. import config

RETRY_STATUS = {429, 500, 502, 503, 504}


def get_json(url: str, *, sec: bool = False, retries: int = 4, timeout: float = 20.0) -> dict:
    headers = {"Accept": "application/json", "User-Agent": "finagent/0.1"}
    if sec:
        if not config.SEC_USER_AGENT:
            raise RuntimeError("SEC requires a contact User-Agent: set SEC_USER_AGENT='Name email@domain'")
        headers["User-Agent"] = config.SEC_USER_AGENT
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_STATUS or attempt == retries:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == retries:
                raise
        time.sleep(min(8.0, 0.5 * 2 ** attempt) + random.uniform(0, 0.25))
    raise RuntimeError("unreachable")
