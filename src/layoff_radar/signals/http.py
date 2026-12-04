"""Shared HTTP session: polite User-Agent, timeouts, retries, simple rate limit."""

from __future__ import annotations

import os
import threading
import time

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

TIMEOUT = 20
_lock = threading.Lock()
_last: dict[str, float] = {}


def user_agent() -> str:
    # SEC requires a descriptive User-Agent with a contact email:
    # https://www.sec.gov/os/accessing-edgar-data
    contact = os.getenv("LR_SEC_USER_AGENT", "").strip()
    return contact or "layoff-radar/0.1 (open-source; https://github.com/Nishviprp/layoff-radar)"


def session() -> requests.Session:
    s = requests.Session()
    retry = Retry(
        total=3, backoff_factor=1.0, status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",)
    )
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.headers.update({"User-Agent": user_agent(), "Accept-Encoding": "gzip, deflate"})
    return s


def throttle(host: str, min_interval: float) -> None:
    """Wait so requests to `host` are at least `min_interval` seconds apart."""
    with _lock:
        wait = _last.get(host, 0) + min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.monotonic()
