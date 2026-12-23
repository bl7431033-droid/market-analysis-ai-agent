"""Minimal Finnhub REST client (free tier: 60 calls/min)."""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger(__name__)
BASE = "https://finnhub.io/api/v1"


class FinnhubError(RuntimeError):
    pass


def get(path: str, key: str | None, **params):
    if not key:
        raise FinnhubError("FINNHUB_API_KEY 未设置（见 .env.example）")
    for attempt in range(3):
        r = requests.get(f"{BASE}{path}", params={**params, "token": key}, timeout=20)
        if r.status_code == 429:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise FinnhubError(f"Finnhub {path} HTTP {r.status_code}: {r.text[:200]}")
        return r.json()
    raise FinnhubError(f"Finnhub {path} rate limited")
