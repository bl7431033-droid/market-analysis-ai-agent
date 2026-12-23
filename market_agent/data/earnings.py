"""Earnings calendar from Finnhub, filtered to watchlist + major tickers."""
from __future__ import annotations

from datetime import date

from . import finnhub

HOUR_LABEL = {"bmo": "BMO（盘前）", "amc": "AMC（盘后）", "dmh": "盘中"}


def get_earnings(start: date, end: date, tracked: set[str], watchlist: set[str], key: str | None) -> list[dict]:
    data = finnhub.get("/calendar/earnings", key, **{"from": start.isoformat(), "to": end.isoformat()})
    out = []
    for e in data.get("earningsCalendar", []):
        sym = (e.get("symbol") or "").upper()
        if sym not in tracked:
            continue
        out.append({
            "date": e.get("date"),
            "symbol": sym,
            "watchlist": sym in watchlist,
            "hour": HOUR_LABEL.get(e.get("hour") or "", "时间未定"),
            "eps_estimate": e.get("epsEstimate"),
            "revenue_estimate": e.get("revenueEstimate"),
            "quarter": f"Q{e.get('quarter')} {e.get('year')}" if e.get("quarter") else None,
            "source": "Finnhub earnings calendar",
        })
    out.sort(key=lambda x: (x["date"], not x["watchlist"], x["symbol"]))
    return out


if __name__ == "__main__":
    import json
    from datetime import timedelta

    from ..config import load_config

    cfg = load_config()
    today = date.today()
    rows = get_earnings(today, today + timedelta(days=7), cfg.tracked, set(cfg.watchlist), cfg.finnhub_key)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
