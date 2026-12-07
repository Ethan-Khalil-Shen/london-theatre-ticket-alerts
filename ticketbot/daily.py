"""每天定时运行（后台服务用）：算这一次该不该跑、汇总推送的文字。时间都按英国时间。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any

from .timeutil import LONDON, fmt_london, london_dt, parse_iso

BOOK_AHEAD = timedelta(hours=48)  # 每次运行，预约接下来多久的提醒（ntfy 最多能预约 3 天）
RETRY_AFTER = timedelta(hours=1)  # 某一次没全部成功（比如断网），隔多久再试


def last_slot(now: datetime, at: time) -> datetime:
    """最近一个已经到了的“每天 at 点”（英国时间）。"""
    today = now.astimezone(LONDON).date()
    slot = london_dt(today, at)
    return slot if slot <= now else london_dt(today - timedelta(days=1), at)


def next_slot(now: datetime, at: time) -> datetime:
    """下一个“每天 at 点”。"""
    return london_dt(last_slot(now, at).astimezone(LONDON).date() + timedelta(days=1), at)


def already_ran(record: dict[str, Any] | None, slot: datetime) -> bool:
    """运行记录里，slot 这一次是不是已经跑完了。"""
    done = parse_iso((record or {}).get("last_slot"))
    return done is not None and done >= slot


def is_due(record: dict[str, Any] | None, slot: datetime, now: datetime) -> bool:
    """后台服务叫醒程序时该不该跑：slot 这一次还没跑成功；这一次要是已经试过、没全部成功，离上次试要过了 RETRY_AFTER。"""
    if already_ran(record, slot):
        return False
    tried = parse_iso((record or {}).get("last_run_at"))
    return tried is None or tried < slot or now - tried >= RETRY_AFTER


@dataclass
class DailyReport:
    sent_now: list[str] = field(default_factory=list)  # 这次直接发出的提醒
    booked: list[tuple[datetime, str]] = field(default_factory=list)  # 预约中的提醒：（推送时间，标题）
    newly_booked: int = 0
    cancelled: int = 0
    failures: int = 0  # 推送、预约或撤销没成功的次数
    watchers_checked: int = 0
    watcher_notes: list[str] = field(default_factory=list)  # 有新消息、打不开的网页

    @property
    def ok(self) -> bool:
        return self.failures == 0


def render_summary(report: DailyReport, now: datetime, limit: int = 8) -> tuple[str, str]:
    """每天那条汇总推送的标题和正文。"""
    lines: list[str] = []
    if report.watchers_checked == 0:
        lines.append("网页：没有在用的监控。")
    elif report.watcher_notes:
        lines.append(f"网页：查了 {report.watchers_checked} 个。")
        lines.extend(f"· {note}" for note in report.watcher_notes)
    else:
        lines.append(f"网页：{report.watchers_checked} 个都查过了，没有新消息。")
    if report.sent_now:
        lines.append("刚刚直接发出的提醒：" + "、".join(report.sent_now))
    if report.booked:
        lines.append("已预约的提醒（接下来两天，到点由 ntfy 推送）：")
        lines.extend(f"· {fmt_london(at, now)} {title}" for at, title in report.booked[:limit])
        if len(report.booked) > limit:
            lines.append(f"· 还有 {len(report.booked) - limit} 条")
    else:
        lines.append("接下来两天没有提醒。")
    if report.failures:
        lines.append(f"有 {report.failures} 项没成功（多半是网络问题），下次运行时会再试。")
    return "抢票助手每日检查", "\n".join(lines)
