"""Daily pre-market bias report."""
from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path

from .config import ET, Config
from .data import earnings as earnings_mod
from .data import finnhub, macro
from .data.news import get_news, premarket_window
from .data.snapshot import market_snapshot
from .llm import dumps, make_llm
from .render import DISCLAIMER, Validator, snapshot_table, sources_section, src_md

log = logging.getLogger(__name__)

_SRC = {
    "source": {"type": "string"},
    "url": {"type": "string", "description": "研究笔记/新闻列表中出现过的链接；数据层数字可留空"},
    "published_at": {"type": "string", "description": "YYYY-MM-DD HH:MM ET"},
}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["bias", "confidence", "summary", "drivers", "news", "today_events", "watchlist_notes", "risks"],
    "properties": {
        "bias": {"type": "string", "enum": ["看涨", "看跌", "中性"]},
        "confidence": {"type": "string", "enum": ["低", "中", "高"]},
        "summary": {"type": "string", "description": "2-4 句结论"},
        "drivers": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["point", "direction", "evidence", *_SRC],
                "properties": {
                    "point": {"type": "string"},
                    "direction": {"type": "string", "enum": ["利多", "利空", "中性"]},
                    "evidence": {"type": "string", "description": "具体数据或新闻事实"},
                    **_SRC,
                },
            },
        },
        "news": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["headline", "impact", "tickers", *_SRC],
                "properties": {
                    "headline": {"type": "string", "description": "中文标题"},
                    "impact": {"type": "string", "description": "对市场/个股的影响，一句话"},
                    "tickers": {"type": "array", "items": {"type": "string"}},
                    **_SRC,
                },
            },
        },
        "today_events": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["time_et", "title", "source", "url"],
                "properties": {"time_et": {"type": "string"}, "title": {"type": "string"},
                               "source": {"type": "string"}, "url": {"type": "string"}},
            },
        },
        "watchlist_notes": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False,
                "required": ["symbol", "note", *_SRC],
                "properties": {"symbol": {"type": "string"}, "note": {"type": "string"}, **_SRC},
            },
        },
        "risks": {"type": "array", "items": {"type": "string"}},
    },
}


def collect(cfg: Config, d: date) -> dict:
    prev = macro.previous_trading_day(d)
    since, until = premarket_window(d, prev)
    data: dict = {
        "trade_date": d.isoformat(),
        "previous_trading_day": prev.isoformat(),
        "news_window": f"{since:%Y-%m-%d %H:%M ET} ~ {until:%Y-%m-%d %H:%M ET}",
        "_since": since,
    }
    data["snapshot"] = market_snapshot(cfg.watchlist)
    try:
        data["news"] = get_news(since, until, cfg.watchlist, cfg.finnhub_key)
    except finnhub.FinnhubError as e:
        log.warning("新闻获取失败: %s", e)
        data["news"] = []
    try:
        data["earnings_today"] = earnings_mod.get_earnings(d, d, cfg.tracked, set(cfg.watchlist), cfg.finnhub_key)
    except finnhub.FinnhubError as e:
        log.warning("财报日历获取失败: %s", e)
        data["earnings_today"] = []
    data["fomc_today"] = macro.fomc_events(d, d)
    data["opex_today"] = macro.opex_events(d, d)
    data["early_close"] = macro.nyse_calendar(d, d)["early_closes"]
    return data


def _public(data: dict) -> dict:
    return {k: v for k, v in data.items() if not k.startswith("_")}


def research_prompt(data: dict, wl: list[str]) -> str:
    return f"""今天是 {data['trade_date']}（美股交易日）。请用网络搜索为今天的盘前报告收集信息，写成研究笔记：
1. 新闻时间窗：{data['news_window']}（前一交易日收盘后至今）发布的、影响美股大盘的重要新闻（宏观、美联储、地缘政治、政策、大型科技股等）。
2. 今天（{data['trade_date']}）美国经济数据发布及 ET 时间（优先 bls.gov / bea.gov / census.gov 官方日历）、美联储官员讲话。
3. 自选股 {', '.join(wl)} 在时间窗内的重要新闻。
每条新闻必须写明：来源网站、链接、发布时间（换算成 ET）。时间窗之外的新闻不要列入；查不到发布时间的不要用。不要编造数字。"""


def structure_prompt(data: dict, notes: str) -> str:
    return f"""根据【数据层】和【研究笔记】为 {data['trade_date']} 生成盘前报告 JSON。

规则：
- bias 综合期指、VIX、收益率、美元、海外市场、隔夜新闻和今日事件判断；confidence 反映信号是否一致。
- drivers 3-6 条。引用行情数字时 source 写 "Yahoo Finance"、url 留空、published_at 用该行情的数据时间；数字必须与数据层完全一致。
- news 5-10 条，只能来自数据层 news 列表或研究笔记，url 原样复制，published_at 必须在时间窗 {data['news_window']} 内（ET）。
- today_events：今日经济数据/美联储/财报/期权到期，按时间排序；数据层事件的 source 用数据层给的来源，url 留空或用数据层链接。
- watchlist_notes：仅对有新闻或明显盘前异动的自选股写一句，没有就留空数组。
- 没有可靠来源的内容不要写。

【数据层】
{dumps(_public(data))}

【研究笔记】
{notes}"""


def render(data: dict, result: dict | None, v: Validator, n_sources: int, provider: str = "") -> str:
    snap = data["snapshot"]
    since = data["_since"]
    lines = [f"# 🌅 盘前报告：{data['trade_date']}", "",
             f"生成时间：{datetime.now(ET):%Y-%m-%d %H:%M ET}　|　行情快照：{snap['fetched_at']}　|　新闻时间窗：{data['news_window']}",
             "", DISCLAIMER, ""]
    if data["trade_date"] != datetime.now(ET).date().isoformat():
        lines += ["> ℹ️ 指定的日期不是今天：行情快照是抓取时的最新数据，不是该日盘前的历史数据。", ""]
    if result:
        emoji = {"看涨": "📈", "看跌": "📉", "中性": "➖"}[result["bias"]]
        lines += [f"## 结论：{emoji} **{result['bias']}**（信心：{result['confidence']}）", "", result["summary"], ""]
        drivers = [x for x in result["drivers"] if v.ok_source(x, "driver")
                   and (not x.get("url") or v.ok_time(x, "driver"))]
        if drivers:
            lines += ["## 主要驱动因素"]
            for x in drivers:
                icon = {"利多": "🟢", "利空": "🔴", "中性": "⚪"}[x["direction"]]
                lines.append(f"- {icon} **{x['point']}**：{x['evidence']} {src_md(x)}")
            lines.append("")

    lines += ["## 市场快照", snapshot_table(snap["markets"]), "",
              f"（来源：{snap['source']}）", ""]

    if result:
        events = [e for e in result["today_events"] if v.ok_source(e, "event")]
        if events:
            lines += ["## 今日事件", *[f"- **{e['time_et']}** {e['title']} {src_md(e)}" for e in events], ""]
        news = [n for n in result["news"] if v.ok_source(n, "news") and v.ok_time(n, "news", since)]
        if news:
            lines += ["## 隔夜重要新闻"]
            for n in news:
                tick = f" `{' '.join(n['tickers'])}`" if n["tickers"] else ""
                lines.append(f"- **{n['headline']}**{tick} — {n['impact']} {src_md(n)}")
            lines.append("")

    lines += ["## 自选股", snapshot_table(snap["watchlist"], name_key="symbol"), ""]
    if result:
        notes = [n for n in result["watchlist_notes"] if v.ok_source(n, "watchlist")
                 and (not n.get("url") or v.ok_time(n, "watchlist", since))]
        lines += [f"- **{n['symbol']}**：{n['note']} {src_md(n)}" for n in notes]
        if notes:
            lines.append("")
        if result["risks"]:
            lines += ["## 风险提示", *[f"- {r}" for r in result["risks"]], ""]
    else:
        lines += ["## 新闻（数据层原始）"]
        lines += [f"- {n['headline']} （来源：[{n['source']}，{n['published_at']}]({n['url']})）" for n in data["news"][:15]]
        lines += ["", "> 本次未调用大模型（--no-llm）。", ""]

    lines.append(sources_section(v, [
        f"行情：{snap['source']}，抓取于 {snap['fetched_at']}",
        f"新闻：Finnhub（{len(data['news'])} 条，时间窗 {data['news_window']}）+ {provider} web_search（{n_sources} 个来源）",
        "财报：Finnhub earnings calendar；FOMC：federalreserve.gov；休市：NYSE 交易日历",
    ]))
    return "\n".join(lines) + "\n"


def run(cfg: Config, d: date, use_llm: bool = True) -> Path | None:
    if not macro.is_trading_day(d):
        log.info("%s 不是美股交易日，跳过盘前报告", d)
        return None
    data = collect(cfg, d)
    result, n_sources = None, 0
    allowed = {n["url"] for n in data["news"]} | {macro.FOMC_URL}
    if use_llm:
        llm = make_llm(cfg)
        research = llm.research(research_prompt(data, cfg.watchlist), cfg.research_max_searches)
        allowed |= set(research.sources)
        n_sources = len(research.sources)
        result = llm.structure(structure_prompt(data, research.notes), SCHEMA)
    v = Validator(allowed, data_sources={"Yahoo", "Finnhub", "NYSE", "federalreserve", "规则计算"})
    md = render(data, result, v, n_sources, cfg.provider)
    out = cfg.reports_dir / "daily" / f"{d.isoformat()}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    return out
