"""Pre-market snapshot via yfinance: index futures, VIX, yields, FX, commodities, overseas indices, watchlist."""
from __future__ import annotations

import logging
from datetime import datetime

import yfinance as yf

from ..config import ET

log = logging.getLogger(__name__)

MARKET_SYMBOLS = {
    "ES=F": "标普500期货", "NQ=F": "纳指100期货", "YM=F": "道指期货", "RTY=F": "罗素2000期货",
    "^VIX": "VIX 恐慌指数", "^TNX": "美债10年收益率(%)", "DX-Y.NYB": "美元指数 DXY",
    "CL=F": "WTI 原油", "GC=F": "黄金", "BTC-USD": "比特币",
    "^N225": "日经225", "^HSI": "恒生指数", "000001.SS": "上证指数", "^GDAXI": "德国DAX", "^FTSE": "英国富时100",
}


def _quote(sym: str) -> dict | None:
    try:
        t = yf.Ticker(sym)
        hist = t.history(period="5d", interval="1d", prepost=False)
        if hist.empty or len(hist) < 2:
            return None
        prev_close = float(hist["Close"].iloc[-2])
        last = float(hist["Close"].iloc[-1])
        ts = hist.index[-1]
        as_of = f"{ts:%Y-%m-%d} 日线收盘"
        # 盘前/盘后/盘中最新价（5 分钟线，含延长时段）
        intraday = t.history(period="1d", interval="5m", prepost=True)
        if not intraday.empty:
            last_i = float(intraday["Close"].iloc[-1])
            ts_i = intraday.index[-1].tz_convert(ET)
            if ts_i.date() > ts.date():
                # 新交易日的价格：以最近一个日线收盘为基准
                prev_close = last
            if ts_i.date() >= ts.date():
                last = last_i
                hm = ts_i.hour * 60 + ts_i.minute
                session = "盘前" if hm < 570 else ("盘后" if hm >= 960 else "")
                as_of = f"{ts_i:%Y-%m-%d %H:%M} ET{(' ' + session) if session else ''}"
        return {
            "last": round(last, 4),
            "prev_close": round(prev_close, 4),
            "change_pct": round((last / prev_close - 1) * 100, 2) if prev_close else None,
            "as_of": as_of,
        }
    except Exception as e:
        log.warning("yfinance %s 失败: %s", sym, e)
        return None


def market_snapshot(watchlist: list[str]) -> dict:
    markets = []
    for sym, name in MARKET_SYMBOLS.items():
        q = _quote(sym)
        if q:
            markets.append({"symbol": sym, "name": name, **q})
    stocks = []
    for sym in watchlist:
        q = _quote(sym)
        if q:
            stocks.append({"symbol": sym, **q})
    return {
        "fetched_at": datetime.now(ET).strftime("%Y-%m-%d %H:%M ET"),
        "source": "Yahoo Finance (yfinance)，可能有 10-15 分钟延迟",
        "markets": markets,
        "watchlist": stocks,
    }


if __name__ == "__main__":
    import json

    from ..config import load_config
    print(json.dumps(market_snapshot(load_config().watchlist), ensure_ascii=False, indent=2))
