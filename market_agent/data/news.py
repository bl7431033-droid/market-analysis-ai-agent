"""News from Finnhub, normalised to {headline, source, url, published_at (ET), tickers, summary}."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from ..config import ET
from . import finnhub

log = logging.getLogger(__name__)


def _norm(item: dict, ticker: str | None = None) -> dict | None:
    url, ts, headline = item.get("url"), item.get("datetime"), item.get("headline")
    if not (url and ts and headline):
        return None  # 缺来源/时间的新闻一律丢弃
    pub = datetime.fromtimestamp(int(ts), tz=timezone.utc).astimezone(ET)
    tickers = {t for t in (item.get("related") or "").split(",") if t}
    if ticker:
        tickers.add(ticker)
    return {
        "headline": headline.strip(),
        "source": item.get("source") or "未知",
        "url": url,
        "published_at": pub.strftime("%Y-%m-%d %H:%M ET"),
        "_ts": pub,
        "tickers": sorted(tickers),
        "summary": (item.get("summary") or "")[:400],
    }


def get_news(since: datetime, until: datetime, watchlist: list[str], key: str | None,
             max_general: int = 40, max_per_ticker: int = 5) -> list[dict]:
    """News published in [since, until] (tz-aware). Deduped by URL, newest first."""
    items: list[dict] = []
    try:
        for it in finnhub.get("/news", key, category="general"):
            n = _norm(it)
            if n:
                items.append(n)
    except finnhub.FinnhubError as e:
        log.warning("general news: %s", e)

    d_from, d_to = (since - timedelta(days=1)).date(), until.date()
    for sym in watchlist:
        try:
            rows = finnhub.get("/company-news", key, symbol=sym, **{"from": d_from.isoformat(), "to": d_to.isoformat()})
        except finnhub.FinnhubError as e:
            log.warning("company news %s: %s", sym, e)
            continue
        kept = [n for n in (_norm(r, sym) for r in rows) if n and since <= n["_ts"] <= until]
        kept.sort(key=lambda n: n["_ts"], reverse=True)
        items.extend(kept[:max_per_ticker])

    seen, out = set(), []
    for n in sorted(items, key=lambda n: n["_ts"], reverse=True):
        if n["url"] in seen or not (since <= n["_ts"] <= until):
            continue
        seen.add(n["url"])
        out.append(n)
    general = [n for n in out if not set(n["tickers"]) & set(watchlist)][:max_general]
    company = [n for n in out if set(n["tickers"]) & set(watchlist)]
    result = sorted(general + company, key=lambda n: n["_ts"], reverse=True)
    for n in result:
        n.pop("_ts", None)
    return result


def premarket_window(trade_date: date, prev_trading_day: date, now: datetime | None = None) -> tuple[datetime, datetime]:
    """前一交易日 16:00 ET 到现在（或当日 09:30 ET，取较早者）。"""
    since = datetime.combine(prev_trading_day, datetime.min.time(), ET).replace(hour=16)
    open_ = datetime.combine(trade_date, datetime.min.time(), ET).replace(hour=9, minute=30)
    now = now or datetime.now(ET)
    return since, min(now, open_)


if __name__ == "__main__":
    import json

    from ..config import load_config
    from .macro import previous_trading_day

    cfg = load_config()
    today = date.today()
    since, until = premarket_window(today, previous_trading_day(today))
    print(f"window: {since} -> {until}")
    print(json.dumps(get_news(since, until, cfg.watchlist, cfg.finnhub_key)[:15], ensure_ascii=False, indent=2))
