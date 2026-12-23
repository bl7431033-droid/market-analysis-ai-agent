"""FOMC meetings (parsed from federalreserve.gov), monthly OpEx, NYSE holidays / early closes."""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

import pandas_market_calendars as mcal
import requests

log = logging.getLogger(__name__)

FOMC_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], start=1)}
ABBR = {m[:3]: i for m, i in MONTHS.items()}

# 回退用静态表（来源 federalreserve.gov，每年需按官网核对更新）：(会议第一天, 决议日)
FOMC_FALLBACK = [
    (date(2026, 1, 27), date(2026, 1, 28)), (date(2026, 3, 17), date(2026, 3, 18)),
    (date(2026, 4, 28), date(2026, 4, 29)), (date(2026, 6, 16), date(2026, 6, 17)),
    (date(2026, 7, 28), date(2026, 7, 29)), (date(2026, 9, 15), date(2026, 9, 16)),
    (date(2026, 10, 27), date(2026, 10, 28)), (date(2026, 12, 8), date(2026, 12, 9)),
]


def _month_num(text: str) -> tuple[int, int]:
    """'January' -> (1,1); 'Apr/May' -> (4,5)."""
    parts = text.split("/")
    nums = [MONTHS.get(p) or ABBR.get(p[:3]) for p in parts]
    return nums[0], nums[-1]


def fetch_fomc_meetings() -> tuple[list[dict], str]:
    """Return (meetings, source). Each meeting: start, decision_date, sep (has projections)."""
    try:
        html = requests.get(FOMC_URL, timeout=20, headers={"User-Agent": "Mozilla/5.0"}).text
        meetings = []
        panels = re.split(r'<h4><a id="\d+">(\d{4}) FOMC Meetings</a></h4>', html)
        # panels: [pre, year1, body1, year2, body2, ...]
        for year_s, body in zip(panels[1::2], panels[2::2]):
            year = int(year_s)
            for m_txt, d_txt in re.findall(
                r'fomc-meeting__month[^>]*><strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<',
                body, flags=re.S):
                m1, m2 = _month_num(m_txt.strip())
                d_clean = d_txt.strip()
                sep = "*" in d_clean
                nums = [int(x) for x in re.findall(r"\d+", d_clean)]
                if not nums or not m1:
                    continue
                start = date(year, m1, nums[0])
                end = date(year, m2, nums[-1])
                notation = "(notation vote)" in d_clean.lower() or "unscheduled" in d_clean.lower()
                meetings.append({"start": start, "decision_date": end, "sep": sep, "unscheduled": notation})
        if meetings:
            return meetings, FOMC_URL
        log.warning("FOMC 页面解析为空，使用静态表")
    except Exception as e:  # network / layout change
        log.warning("FOMC 页面抓取失败（%s），使用静态表", e)
    return ([{"start": s, "decision_date": d, "sep": None, "unscheduled": False} for s, d in FOMC_FALLBACK],
            "macro.py 静态表（federalreserve.gov，需核实）")


def fomc_events(start: date, end: date) -> list[dict]:
    meetings, source = fetch_fomc_meetings()
    out = []
    for m in meetings:
        if m["unscheduled"]:
            continue
        if start <= m["decision_date"] <= end or start <= m["start"] <= end:
            sep_note = "，含经济预测 SEP/点阵图" if m["sep"] else ""
            out.append({
                "date": m["decision_date"].isoformat(),
                "time_et": "14:00 ET 声明 / 14:30 ET 记者会",
                "event": f"FOMC 利率决议（会议 {m['start']:%m-%d} 至 {m['decision_date']:%m-%d}{sep_note}）",
                "source": source,
            })
    return out


def third_friday(year: int, month: int) -> date:
    d = date(year, month, 15)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def opex_events(start: date, end: date) -> list[dict]:
    out = []
    d = date(start.year, start.month, 1)
    while d <= end:
        tf = third_friday(d.year, d.month)
        while not is_trading_day(tf):  # 例如耶稣受难日，提前到前一交易日
            tf -= timedelta(days=1)
        if start <= tf <= end:
            quad = d.month in (3, 6, 9, 12)
            out.append({
                "date": tf.isoformat(),
                "time_et": "全天",
                "event": "季度四巫日（股指/个股期权+期货到期）" if quad else "月度期权到期 (OpEx)",
                "source": "规则计算：每月第三个周五（遇假日提前）",
            })
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def nyse_calendar(start: date, end: date) -> dict:
    """Trading days, holidays (weekdays closed) and early closes in [start, end]."""
    nyse = mcal.get_calendar("NYSE")
    sched = nyse.schedule(start_date=start, end_date=end)
    trading = {ts.date() for ts in sched.index}
    holidays = []
    d = start
    while d <= end:
        if d.weekday() < 5 and d not in trading:
            holidays.append({"date": d.isoformat(), "time_et": "全天", "event": "美股休市",
                             "source": "NYSE 交易日历 (pandas_market_calendars)"})
        d += timedelta(days=1)
    early = []
    for ts, row in sched.iterrows():
        close_et = row["market_close"].tz_convert("America/New_York")
        if close_et.hour < 16:
            early.append({"date": ts.date().isoformat(), "time_et": f"{close_et:%H:%M} ET 提前收盘",
                          "event": "美股提前收盘", "source": "NYSE 交易日历 (pandas_market_calendars)"})
    return {"trading_days": sorted(trading), "holidays": holidays, "early_closes": early}


def is_trading_day(d: date) -> bool:
    return not mcal.get_calendar("NYSE").schedule(start_date=d, end_date=d).empty


def previous_trading_day(d: date) -> date:
    sched = mcal.get_calendar("NYSE").schedule(start_date=d - timedelta(days=10), end_date=d - timedelta(days=1))
    return sched.index[-1].date()


if __name__ == "__main__":
    import json
    today = date.today()
    end = today + timedelta(days=14)
    print(json.dumps({
        "fomc": fomc_events(today - timedelta(days=60), today + timedelta(days=60)),
        "opex": opex_events(today, end),
        "calendar": {k: v for k, v in nyse_calendar(today, end).items() if k != "trading_days"},
    }, ensure_ascii=False, indent=2, default=str))
