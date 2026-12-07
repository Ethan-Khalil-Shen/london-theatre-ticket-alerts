"""提醒的时间计算：哪天、几点开始、提前多久推送。所有时间按伦敦时间理解。"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .config import Reminder
from .timeutil import LONDON, fmt_london, london_dt


@dataclass(frozen=True)
class Trigger:
    reminder: Reminder
    event_at: datetime  # 开始时间（带时区）
    lead: int  # 提前几分钟推送

    @property
    def fire_at(self) -> datetime:
        return self.event_at - timedelta(minutes=self.lead)

    @property
    def key(self) -> str:
        """用来记住“这一条已经发过了”。"""
        return f"{self.reminder.id}|{self.event_at.astimezone(LONDON).isoformat()}|{self.lead}"

    @property
    def booking_id(self) -> str:
        """预约在 ntfy 上用的编号。同一条提醒每次算出来都一样，所以再预约一次就是替换原来那条。"""
        return "tb" + hashlib.sha1(self.key.encode("utf-8")).hexdigest()[:20]


def _event_dates(rem: Reminder, first: date, last: date) -> Iterator[date]:
    if rem.dates is not None:
        candidates: Iterable[date] = (d for d in rem.dates if first <= d <= last)
    else:
        weekdays = rem.days or frozenset()
        span = (last - first).days + 1
        candidates = (
            d for d in (first + timedelta(days=i) for i in range(span)) if d.weekday() in weekdays
        )
    for d in candidates:
        if rem.start and d < rem.start:
            continue
        if rem.end and d > rem.end:
            continue
        if d in rem.exclude_dates:
            continue
        yield d


def triggers_between(reminders: Sequence[Reminder], after: datetime, until: datetime) -> list[Trigger]:
    """推送时间落在 (after, until] 之间的所有提醒，按时间排序。"""
    out: list[Trigger] = []
    for rem in reminders:
        if not rem.enabled:
            continue
        first = after.astimezone(LONDON).date() - timedelta(days=1)
        last = (until + timedelta(minutes=max(rem.lead_minutes))).astimezone(LONDON).date() + timedelta(days=1)
        for d in _event_dates(rem, first, last):
            for t in rem.times:
                event_at = london_dt(d, t)
                for lead in rem.lead_minutes:
                    trig = Trigger(rem, event_at, lead)
                    if after < trig.fire_at <= until:
                        out.append(trig)
    out.sort(key=lambda tr: (tr.fire_at, tr.reminder.id, -tr.lead))
    return out


def due_triggers(
    reminders: Sequence[Reminder], last_tick: datetime, now: datetime, late_grace: timedelta
) -> list[tuple[Trigger, tuple[str, ...]]]:
    """这一轮该发的提醒。

    - 推送时间落在 (last_tick, now] 之间；
    - 已经开始超过 late_grace 的不再补发（电脑休眠醒来时常见）；
    - 截止类（deadline = true）过了截止时间就不补发，再提醒也来不及了；
    - 同一场有好几条同时到期（比如休眠错过了“提前 60 分钟”那条），只发最接近开始的一条。

    返回 [(要发的那条, 这一场这次到期的所有 key)]，发送成功后把这些 key 都记为已发。
    """
    active = [r for r in reminders if r.enabled]
    if not active:
        return []
    max_lead = max(max(r.lead_minutes) for r in active)
    floor = now - late_grace - timedelta(minutes=max_lead + 1)
    after = max(last_tick, floor)

    groups: dict[tuple[str, datetime], list[Trigger]] = {}
    for trig in triggers_between(active, after, now):
        if now > trig.event_at + late_grace:
            continue
        if trig.reminder.deadline and now > trig.event_at:
            continue
        groups.setdefault((trig.reminder.id, trig.event_at), []).append(trig)

    result = []
    for group in groups.values():
        best = min(group, key=lambda tr: tr.lead)
        result.append((best, tuple(tr.key for tr in group)))
    result.sort(key=lambda item: (item[0].fire_at, item[0].reminder.id))
    return result


def upcoming(reminders: Sequence[Reminder], now: datetime, days: int = 7, limit: int = 200) -> list[Trigger]:
    return triggers_between(reminders, now, now + timedelta(days=days))[:limit]


def fmt_lead(minutes: int) -> str:
    if minutes == 0:
        return "准点"
    if minutes % 1440 == 0:
        return f"提前 {minutes // 1440} 天"
    if minutes % 60 == 0:
        return f"提前 {minutes // 60} 小时"
    return f"提前 {minutes} 分钟"


def event_word(rem: Reminder) -> str:
    """这个时间点怎么称呼：抽签报名这类是“截止”，其余是“开始”。"""
    return "截止" if rem.deadline else "开始"


def render(trig: Trigger, now: datetime) -> tuple[str, str]:
    """推送的标题和正文。"""
    rem = trig.reminder
    word = event_word(rem)
    start = fmt_london(trig.event_at, now)
    mins = round((trig.event_at - now).total_seconds() / 60)
    if mins >= 120:
        hours, rest = divmod(mins, 60)
        when = f"{start} {word}，还有约 {hours} 小时" + (f" {rest} 分钟" if rest else "")
    elif mins > 0:
        when = f"{start} {word}，还有 {mins} 分钟"
    elif mins == 0:
        when = f"现在{word}（{start}）"
    else:
        when = f"已经{word} {-mins} 分钟了（{start}）"
    body = when + (f"\n{rem.message}" if rem.message else "")
    return rem.title, body
