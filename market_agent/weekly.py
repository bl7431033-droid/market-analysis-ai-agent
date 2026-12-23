"""Weekly event calendar report."""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import ET, Config
from .data import earnings as earnings_mod
from .data import finnhub, macro
from .llm import dumps, make_llm
from .render import DISCLAIMER, Validator, fmt_num, sources_section, src_md

log = logging.getLogger(__name__)
WEEKDAYS = "一二三四五六日"

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "macro_events", "earnings_highlights", "risks"],
    "properties": {
        "summary": {"type": "string", "description": "本周市场主线概述，3-5 句"},
        "macro_events": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["date", "time_et", "title", "category", "importance", "prior", "consensus",
                             "why_it_matters", "source", "url"],
                "properties": {
                    "date": {"type": "string", "description": "YYYY-MM-DD"},
                    "time_et": {"type": "string", "description": "如 08:30 ET；未知写 未确认"},
                    "title": {"type": "string"},
                    "category": {"type": "string", "enum": ["经济数据", "央行/美联储", "国债拍卖", "政策/政治", "其他"]},
                    "importance": {"type": "string", "enum": ["高", "中", "低"]},
                    "prior": {"type": "string", "description": "前值，无可靠来源写 未确认"},
                    "consensus": {"type": "string", "description": "市场预期，无可靠来源写 未确认"},
                    "why_it_matters": {"type": "string"},
                    "source": {"type": "string"},
                    "url": {"type": "string", "description": "必须是研究笔记中出现过的链接"},
                },
            },
        },
        "earnings_highlights": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["symbol", "note", "source", "url"],
                "properties": {
                    "symbol": {"type": "string"},
                    "note": {"type": "string", "description": "本季关注点，1-2 句"},
                    "source": {"type": "string"},
                    "url": {"type": "string"},
                },
            },
        },
        "risks": {"type": "array", "items": {"type": "string"}},
    },
}


def week_range(d: date) -> tuple[date, date]:
    start = d if d.weekday() == 0 else d + timedelta(days=(7 - d.weekday()) % 7 or 7)
    return start, start + timedelta(days=4)


def collect(cfg: Config, start: date, end: date) -> dict:
    data: dict = {"week": f"{start} ~ {end}"}
    try:
        data["earnings"] = earnings_mod.get_earnings(start, end, cfg.tracked, set(cfg.watchlist), cfg.finnhub_key)
    except finnhub.FinnhubError as e:
        log.warning("财报日历获取失败: %s", e)
        data["earnings"] = []
        data["earnings_error"] = str(e)
    data["fomc"] = macro.fomc_events(start, end)
    data["opex"] = macro.opex_events(start, end)
    cal = macro.nyse_calendar(start, end)
    data["holidays"], data["early_closes"] = cal["holidays"], cal["early_closes"]
    return data


def research_prompt(data: dict, start: date, end: date) -> str:
    wl_earn = [e["symbol"] for e in data["earnings"]][:20]
    return f"""请用网络搜索整理 {start}（周一）至 {end}（周五）这一周美国市场的重要事件，写成研究笔记。

需要覆盖：
1. 美国经济数据发布：CPI、PPI、非农/失业率、初请失业金、PCE、GDP、零售销售、ISM、消费者信心/密歇根、住房数据、JOLTS 等——
   优先查官方日历（bls.gov/schedule、bea.gov/news/schedule、census.gov 经济指标日历），列出 日期、ET 发布时间、前值、市场预期。
2. 美联储：官员讲话、会议纪要、褐皮书等（FOMC 会议日期已由官网数据提供：{dumps(data['fomc'])}）。
3. 重要国债拍卖、政策/政治事件（关税、财政、政府停摆等）、其他央行决议（ECB、BOJ、BOE）。
4. 以下公司本周财报的市场关注点（1-2 句）：{', '.join(wl_earn) or '无'}。

要求：每条信息注明来源网站和链接；前值/预期只写搜索结果里明确出现的数字，查不到写“未确认”；不要编造。"""


def structure_prompt(data: dict, notes: str, start: date, end: date) -> str:
    return f"""根据下面的【数据层】和【研究笔记】生成 {start} ~ {end} 周报的结构化 JSON。

规则：
- macro_events 只放研究笔记里有来源链接支持的事件，url 必须原样复制笔记中的链接。FOMC/OpEx/休市/财报日期已由数据层提供，不要放进 macro_events。
- earnings_highlights 只写数据层 earnings 列表里的公司，按重要性挑最多 10 家；若没有可靠来源，source 写 "Finnhub earnings calendar"、url 留空，note 只陈述数据层事实。
- 前值、预期没有来源就写“未确认”。

【数据层】
{dumps(data)}

【研究笔记】
{notes}"""


def render(data: dict, result: dict | None, v: Validator, start: date, end: date, research_sources: int,
           provider: str = "") -> str:
    now = datetime.now(ET).strftime("%Y-%m-%d %H:%M ET")
    by_day: dict[str, list[str]] = defaultdict(list)
    for e in data["holidays"] + data["early_closes"]:
        by_day[e["date"]].append(f"🚫 **{e['event']}** — {e['time_et']}（来源：{e['source']}）")
    for e in data["fomc"]:
        link = f"[{e['source']}]({e['source']})" if e["source"].startswith("http") else e["source"]
        by_day[e["date"]].append(f"🏛️ **{e['event']}** — {e['time_et']}（来源：{link}）")
    for e in data["opex"]:
        by_day[e["date"]].append(f"📅 **{e['event']}**（来源：{e['source']}）")
    if result:
        for e in result["macro_events"]:
            if not v.ok_source(e, "macro"):
                continue
            star = "🔥" if e["importance"] == "高" else ("•" if e["importance"] == "中" else "·")
            extra = f"前值 {e['prior']} / 预期 {e['consensus']}"
            by_day[e["date"]].append(
                f"{star} **{e['time_et']} {e['title']}**（{e['category']}，重要性：{e['importance']}）— {extra}。"
                f"{e['why_it_matters']} {src_md(e)}")

    lines = [f"# 📆 美股周报：{start} ~ {end}", "", f"生成时间：{now}", "", DISCLAIMER, ""]
    if result:
        lines += ["## 本周主线", result["summary"], ""]
    lines += ["## 每日事件日历", ""]
    d = start
    while d <= end:
        key = d.isoformat()
        lines.append(f"### 周{WEEKDAYS[d.weekday()]} {key}")
        items = by_day.get(key, [])
        earn = [x for x in data["earnings"] if x["date"] == key]
        if earn:
            items.append("💼 **财报**：" + "；".join(
                f"{'⭐' if x['watchlist'] else ''}{x['symbol']} {x['hour']}" for x in earn))
        lines += [f"- {i}" for i in items] if items else ["- 暂无重要事件"]
        lines.append("")
        d += timedelta(days=1)

    lines += ["## 财报明细", ""]
    if data["earnings"]:
        lines += ["| 日期 | 公司 | 时间 | 季度 | EPS 预期 | 营收预期 |", "|---|---|---|---|---:|---:|"]
        for x in data["earnings"]:
            lines.append(f"| {x['date']} | {'⭐' if x['watchlist'] else ''}{x['symbol']} | {x['hour']} | "
                         f"{x['quarter'] or '—'} | {fmt_num(x['eps_estimate'])} | {fmt_num(x['revenue_estimate'])} |")
        lines.append("\n（来源：Finnhub earnings calendar；财报日期可能变动，以公司 IR 公告为准）")
    else:
        lines.append(f"本周无重点公司财报。{data.get('earnings_error', '')}")
    lines.append("")

    if result:
        hl = [h for h in result["earnings_highlights"] if v.ok_source(h, "earnings")]
        if hl:
            lines += ["## 财报看点", *[f"- **{h['symbol']}**：{h['note']} {src_md(h)}" for h in hl], ""]
        if result["risks"]:
            lines += ["## 本周风险提示", *[f"- {r}" for r in result["risks"]], ""]
    else:
        lines += ["> 本次未调用大模型（--no-llm），仅包含数据层事件。", ""]

    notes = [
        "财报：Finnhub earnings calendar",
        f"FOMC：{data['fomc'][0]['source'] if data['fomc'] else macro.FOMC_URL}",
        "休市/提前收盘：NYSE 交易日历 (pandas_market_calendars)",
        "OpEx：规则计算（每月第三个周五）",
        f"宏观数据/解读：{provider} web_search，共检索到 {research_sources} 个来源（每条事件均附原文链接）",
        f"报告生成：{now}",
    ]
    lines += [sources_section(v, notes)]
    return "\n".join(lines) + "\n"


def run(cfg: Config, ref: date, use_llm: bool = True) -> Path:
    start, end = week_range(ref)
    log.info("周报：%s ~ %s", start, end)
    data = collect(cfg, start, end)
    result, n_sources = None, 0
    allowed = {macro.FOMC_URL}
    if use_llm:
        llm = make_llm(cfg)
        research = llm.research(research_prompt(data, start, end), cfg.research_max_searches)
        allowed |= set(research.sources)
        n_sources = len(research.sources)
        result = llm.structure(structure_prompt(data, research.notes, start, end), SCHEMA)
    v = Validator(allowed, data_sources={"Finnhub", "NYSE", "Yahoo"})
    md = render(data, result, v, start, end, n_sources, cfg.provider)
    iso = start.isocalendar()
    out = cfg.reports_dir / "weekly" / f"{iso.year}-W{iso.week:02d}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    return out
