from datetime import date, datetime, time, timedelta, timezone

from conftest import make_reminder

from ticketbot.reminders import due_triggers, fmt_lead, render, triggers_between, upcoming

UTC = timezone.utc
GRACE = timedelta(minutes=10)


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def test_winter_time_equals_utc():
    r = make_reminder(lead_minutes=(5,))
    trigs = triggers_between([r], utc(2026, 12, 4, 9, 0), utc(2026, 12, 4, 10, 0))
    assert [t.fire_at for t in trigs] == [utc(2026, 12, 4, 9, 55)]


def test_follows_british_summer_time():
    # 2027-03-28（周日）起夏令时：伦敦 10:00 = UTC 09:00
    r = make_reminder(lead_minutes=(0,))
    trigs = triggers_between([r], utc(2027, 3, 27, 0, 0), utc(2027, 3, 29, 23, 0))
    assert [t.fire_at.astimezone(UTC) for t in trigs] == [
        utc(2027, 3, 27, 10, 0), utc(2027, 3, 28, 9, 0), utc(2027, 3, 29, 9, 0),
    ]


def test_weekly_days_only():
    assert date(2026, 12, 4).weekday() == 4  # 周五
    r = make_reminder(days=frozenset({4}), lead_minutes=(0,))
    trigs = triggers_between([r], utc(2026, 11, 30, 0, 0), utc(2026, 12, 14, 0, 0))
    assert [t.event_at.date() for t in trigs] == [date(2026, 12, 4), date(2026, 12, 11)]


def test_once_dates_with_several_leads():
    r = make_reminder(days=None, dates=(date(2027, 1, 8),), lead_minutes=(1440, 60, 10))
    trigs = triggers_between([r], utc(2027, 1, 1, 0, 0), utc(2027, 1, 9, 0, 0))
    assert [t.lead for t in trigs] == [1440, 60, 10]
    assert trigs[0].fire_at == utc(2027, 1, 7, 10, 0)


def test_bounds_and_excluded_dates():
    r = make_reminder(start=date(2026, 12, 20), end=date(2026, 12, 27),
                      exclude_dates=frozenset({date(2026, 12, 25)}), lead_minutes=(0,))
    trigs = triggers_between([r], utc(2026, 12, 1, 0, 0), utc(2027, 1, 5, 0, 0))
    days = [t.event_at.day for t in trigs]
    assert days == [20, 21, 22, 23, 24, 26, 27]


def test_disabled_reminder_is_ignored():
    r = make_reminder(enabled=False)
    assert triggers_between([r], utc(2026, 12, 4, 0, 0), utc(2026, 12, 5, 0, 0)) == []


def test_due_normal_tick():
    r = make_reminder(lead_minutes=(5,))
    due = due_triggers([r], utc(2026, 12, 4, 9, 54, 50), utc(2026, 12, 4, 9, 55, 10), GRACE)
    assert len(due) == 1 and due[0][0].lead == 5


def test_due_after_sleep_sends_only_closest_lead():
    # 电脑 8:00 睡着、9:58 醒来：提前 60 分钟和提前 5 分钟都错过了，只补发一条
    r = make_reminder(lead_minutes=(60, 5))
    due = due_triggers([r], utc(2026, 12, 4, 8, 0), utc(2026, 12, 4, 9, 58), GRACE)
    assert len(due) == 1
    trig, keys = due[0]
    assert trig.lead == 5 and len(keys) == 2


def test_due_late_within_grace_and_not_after():
    r = make_reminder(lead_minutes=(5,))
    assert due_triggers([r], utc(2026, 12, 4, 9, 0), utc(2026, 12, 4, 10, 8), GRACE)
    assert due_triggers([r], utc(2026, 12, 4, 9, 0), utc(2026, 12, 4, 10, 11), GRACE) == []


def test_due_long_gap_does_not_flood():
    r = make_reminder(lead_minutes=(5,))
    due = due_triggers([r], utc(2026, 11, 1, 0, 0), utc(2026, 12, 4, 9, 56), GRACE)
    assert [t.event_at.day for t, _ in due] == [4]


def test_upcoming_sorted():
    a = make_reminder(id="a", times=(time(11, 0),), lead_minutes=(0,))
    b = make_reminder(id="b", times=(time(10, 0),), lead_minutes=(0,))
    trigs = upcoming([a, b], utc(2026, 12, 4, 0, 0), days=1)
    assert [t.reminder.id for t in trigs] == ["b", "a"]


def test_render_texts():
    r = make_reminder(message="£25 起")
    t = triggers_between([r], utc(2026, 12, 4, 9, 0), utc(2026, 12, 4, 10, 0))[0]
    title, body = render(t, utc(2026, 12, 4, 9, 55))
    assert title == "测试提醒"
    assert body == "今天（周五）10:00 开始，还有 5 分钟\n£25 起"
    _, late = render(t, utc(2026, 12, 4, 10, 3))
    assert late.startswith("已经开始 3 分钟了")


def test_deadline_wording_and_no_late_send():
    # 抽签报名 13:00 截止，提前 60 分钟提醒（2026-12-03 是周四）
    r = make_reminder(times=(time(13, 0),), lead_minutes=(60,), deadline=True)
    t = triggers_between([r], utc(2026, 12, 3, 11, 0), utc(2026, 12, 3, 12, 0))[0]
    assert render(t, utc(2026, 12, 3, 12, 0))[1] == "今天（周四）13:00 截止，还有 60 分钟"
    # 电脑睡过了 12:00 那条，醒来还没到截止：照常补发
    assert due_triggers([r], utc(2026, 12, 3, 11, 0), utc(2026, 12, 3, 12, 50), GRACE)
    # 醒来已经过了截止时间：不发；普通提醒在宽限期内还会补发
    assert due_triggers([r], utc(2026, 12, 3, 11, 0), utc(2026, 12, 3, 13, 5), GRACE) == []
    normal = make_reminder(times=(time(13, 0),), lead_minutes=(60,))
    assert due_triggers([normal], utc(2026, 12, 3, 11, 0), utc(2026, 12, 3, 13, 5), GRACE)


def test_fmt_lead():
    assert [fmt_lead(m) for m in (0, 5, 60, 1440)] == ["准点", "提前 5 分钟", "提前 1 小时", "提前 1 天"]
