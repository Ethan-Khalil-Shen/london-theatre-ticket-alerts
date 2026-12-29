"""时间工具：程序里所有“几点”都按伦敦时间理解（自动处理夏令时）。"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
WEEKDAY_CN = "一二三四五六日"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def london_dt(d: date, t: time) -> datetime:
    """伦敦当地某天某时。"""
    return datetime.combine(d, t, tzinfo=LONDON)


def fmt_london(dt: datetime, now: datetime | None = None) -> str:
    """例：今天（周四）10:00、明天（周五）09:55、12月26日（周六）19:30。"""
    local = dt.astimezone(LONDON)
    today = (now or now_utc()).astimezone(LONDON).date()
    diff = (local.date() - today).days
    if diff == 0:
        day = "今天"
    elif diff == 1:
        day = "明天"
    elif diff == -1:
        day = "昨天"
    else:
        day = f"{local.month}月{local.day}日"
    return f"{day}（周{WEEKDAY_CN[local.weekday()]}）{local:%H:%M}"


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
