"""Validation (source / time whitelist) and Markdown rendering."""
from __future__ import annotations

import logging
import re
from datetime import datetime

from .config import ET

log = logging.getLogger(__name__)

TS_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}):(\d{2}) ET$")
DISCLAIMER = "> ⚠️ 本报告由 AI 根据公开数据自动生成，仅供参考，不构成投资建议。"


def parse_et(s: str | None) -> datetime | None:
    m = TS_RE.match((s or "").strip())
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}", "%Y-%m-%d %H:%M").replace(tzinfo=ET)
    except ValueError:
        return None


_TRACKING = re.compile(r"^(utm_\w+|trk|sec_ak_reference|lctg)$")


def clean_url(url: str) -> str:
    """去掉 utm_source=openai 等追踪参数，保留其余查询参数。"""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    parts = urlsplit((url or "").strip())
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)]
    return urlunsplit(parts._replace(query=urlencode(q)))


class Validator:
    """Keeps only items whose URL was actually seen (data layer / web_search) and whose time is valid."""

    def __init__(self, allowed_urls: set[str], data_sources: set[str]):
        self.allowed = {clean_url(u) for u in allowed_urls}
        self.data_sources = data_sources
        self.dropped: list[str] = []

    def ok_source(self, item: dict, label: str) -> bool:
        url, src = (item.get("url") or "").strip(), (item.get("source") or "").strip()
        if not src:
            return self._drop(label, item, "缺少来源名称")
        if url:
            url = item["url"] = clean_url(url)
            if url not in self.allowed:
                return self._drop(label, item, f"链接不在实际检索结果中: {url}")
            return True
        if any(src.startswith(d) for d in self.data_sources):
            return True
        return self._drop(label, item, "缺少链接且不是数据层来源")

    def ok_time(self, item: dict, label: str, since: datetime | None = None, key: str = "published_at") -> bool:
        ts = parse_et(item.get(key))
        if ts is None:
            return self._drop(label, item, f"发布时间缺失或格式错误: {item.get(key)!r}")
        if since and ts < since:
            return self._drop(label, item, f"发布时间 {item.get(key)} 早于时间窗 {since:%Y-%m-%d %H:%M ET}")
        return True

    def _drop(self, label: str, item: dict, why: str) -> bool:
        title = item.get("title") or item.get("headline") or item.get("point") or item.get("note") or ""
        msg = f"[{label}] 丢弃「{title[:60]}」：{why}"
        log.warning(msg)
        self.dropped.append(msg)
        return False


def src_md(item: dict) -> str:
    src = item.get("source") or ""
    url = item.get("url") or ""
    ts = item.get("published_at") or ""
    label = f"{src}，{ts}" if ts else src
    return f"（来源：[{label}]({url})）" if url else f"（来源：{label}）"


def fmt_num(x, digits=2) -> str:
    if x is None:
        return "—"
    if isinstance(x, (int, float)):
        if abs(x) >= 1e9:
            return f"{x / 1e9:.2f}B"
        if abs(x) >= 1e6:
            return f"{x / 1e6:.1f}M"
        return f"{x:,.{digits}f}"
    return str(x)


def pct(x) -> str:
    if x is None:
        return "—"
    arrow = "🟢" if x > 0 else ("🔴" if x < 0 else "⚪")
    return f"{arrow} {x:+.2f}%"


def snapshot_table(rows: list[dict], name_key: str = "name") -> str:
    lines = ["| 品种 | 最新 | 涨跌 | 数据时间 |", "|---|---:|---:|---|"]
    for r in rows:
        name = r.get(name_key) or r["symbol"]
        if name_key == "name":
            name = f"{name} ({r['symbol']})"
        lines.append(f"| {name} | {fmt_num(r['last'])} | {pct(r['change_pct'])} | {r['as_of']} |")
    return "\n".join(lines)


def sources_section(v: Validator, notes: list[str]) -> str:
    out = ["## 数据来源与时间戳", *[f"- {n}" for n in notes]]
    if v.dropped:
        out.append(f"- 已自动剔除 {len(v.dropped)} 条来源/时间不合规的条目（详见日志）")
    return "\n".join(out)
