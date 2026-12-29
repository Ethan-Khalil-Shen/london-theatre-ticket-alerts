from datetime import datetime, time, timedelta, timezone

import pytest
from conftest import FakeFetcher, FakeNotifier

import ticketbot.__main__ as cli
from ticketbot.daily import DailyReport, already_ran, is_due, last_slot, next_slot, render_summary
from ticketbot.engine import Engine
from ticketbot.reminders import triggers_between
from ticketbot.state import State
from ticketbot.watchers import FetchResult

UTC = timezone.utc

RUSH = """
[[reminder]]
id = "rush"
title = "Rush 放票"
days = "daily"
times = ["10:00"]
lead_minutes = [5]
url = "https://example.com/rush"
"""

WATCHERS = """
[[watcher]]
id = "show"
name = "某剧余票"
url = "https://example.com/show"
contains = "Book now"
interval_minutes = 360
"""


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def make(config_dir, tmp_path, *, reminders=RUSH, watchers="", pages=None, notifier=None):
    (config_dir / "reminders.toml").write_text(reminders, encoding="utf-8")
    (config_dir / "watchers.toml").write_text(watchers, encoding="utf-8")
    notifier = notifier or FakeNotifier()
    fetcher = FakeFetcher(pages or [FetchResult(200, "<p>Sold out</p>")])
    state = State(tmp_path / "data" / "state.json")
    return Engine(config_dir, state, notifier, fetcher), notifier, fetcher, state


def reopen(config_dir, state, notifier):
    """模拟第二天重新运行：新的 Engine 读同一个 state.json 和改过的配置。"""
    return Engine(config_dir, State(state.path), notifier, FakeFetcher([FetchResult(200, "")]))


def test_slots_follow_uk_time():
    # 冬天英国时间 = UTC；22:00 之前，最近一次是前一天的 22:00
    assert last_slot(utc(2026, 12, 6, 21, 59), time(22, 0)) == utc(2026, 12, 5, 22, 0)
    assert last_slot(utc(2026, 12, 6, 22, 0), time(22, 0)) == utc(2026, 12, 6, 22, 0)
    # 夏令时：英国 22:00 = UTC 21:00
    assert last_slot(utc(2027, 7, 1, 21, 30), time(22, 0)) == utc(2027, 7, 1, 21, 0)
    assert next_slot(utc(2027, 7, 1, 21, 30), time(22, 0)) == utc(2027, 7, 2, 21, 0)


def test_already_ran():
    slot = utc(2026, 12, 6, 22, 0)
    assert not already_ran(None, slot)
    assert not already_ran({"last_slot": utc(2026, 12, 5, 22, 0).isoformat()}, slot)
    assert already_ran({"last_slot": slot.isoformat()}, slot)


def test_is_due_waits_an_hour_after_a_failed_run():
    slot = utc(2026, 12, 7, 22, 0)
    assert is_due({}, slot, slot)
    assert is_due({"last_run_at": utc(2026, 12, 6, 22, 0).isoformat()}, slot, slot)  # 上次运行是昨天那一次
    failed = {"last_run_at": utc(2026, 12, 7, 22, 0).isoformat()}  # 这一次试过，没全部成功
    assert not is_due(failed, slot, utc(2026, 12, 7, 22, 55))  # 后台服务每 5 分钟叫一次，不跟着每 5 分钟重试
    assert is_due(failed, slot, utc(2026, 12, 7, 23, 0))
    done = {"last_slot": slot.isoformat(), "last_run_at": slot.isoformat()}
    assert not is_due(done, slot, utc(2026, 12, 8, 3, 0))


def test_books_next_two_days_once(config_dir, tmp_path):
    engine, notifier, _, _ = make(config_dir, tmp_path)
    report = engine.run_daily(utc(2026, 12, 6, 22, 0))  # 周日晚上
    assert [s["at"] for s in notifier.scheduled] == [utc(2026, 12, 7, 9, 55), utc(2026, 12, 8, 9, 55)]
    # 正文按推送那一刻写：“今天 10:00 开始，还有 5 分钟”
    assert notifier.scheduled[0]["message"] == "今天（周一）10:00 开始，还有 5 分钟"
    assert notifier.scheduled[0]["url"] == "https://example.com/rush"
    assert report.ok and report.newly_booked == 2 and len(report.booked) == 2
    # 再运行一次（比如按了按钮）：不重复预约
    notifier.scheduled.clear()
    engine.run_daily(utc(2026, 12, 6, 22, 5))
    assert notifier.scheduled == [] and notifier.sent == []


def test_disabled_reminder_is_cancelled(config_dir, tmp_path):
    engine, notifier, _, state = make(config_dir, tmp_path)
    engine.run_daily(utc(2026, 12, 6, 22, 0))
    ids = [s["id"] for s in notifier.scheduled]
    (config_dir / "reminders.toml").write_text(RUSH + "enabled = false\n", encoding="utf-8")
    report = reopen(config_dir, state, notifier).run_daily(utc(2026, 12, 7, 8, 0))
    assert sorted(notifier.cancelled) == sorted(ids)
    assert report.cancelled == 2 and report.booked == []
    assert State(state.path).bookings() == {}


def test_changed_text_replaces_booking_with_same_id(config_dir, tmp_path):
    engine, notifier, _, state = make(config_dir, tmp_path)
    engine.run_daily(utc(2026, 12, 6, 22, 0))
    ids = [s["id"] for s in notifier.scheduled]
    (config_dir / "reminders.toml").write_text(RUSH + 'message = "新的说明"\n', encoding="utf-8")
    notifier.scheduled.clear()
    reopen(config_dir, state, notifier).run_daily(utc(2026, 12, 7, 8, 0))
    assert [s["id"] for s in notifier.scheduled] == ids  # 同一个编号：ntfy 会替换原来那条
    assert notifier.cancelled == []
    assert all(s["message"].endswith("新的说明") for s in notifier.scheduled)


def test_reminder_due_within_a_minute_is_sent_now(config_dir, tmp_path):
    engine, notifier, _, _ = make(config_dir, tmp_path)
    report = engine.run_daily(utc(2026, 12, 7, 9, 54, 30))
    assert [s["title"] for s in notifier.sent] == ["Rush 放票"]
    assert report.sent_now == ["Rush 放票"]
    assert [s["at"] for s in notifier.scheduled] == [utc(2026, 12, 8, 9, 55)]


def test_missed_reminder_within_grace_is_sent_now(config_dir, tmp_path):
    engine, notifier, _, state = make(config_dir, tmp_path)
    state.last_tick = utc(2026, 12, 7, 8, 0)  # Mac 睡过了 9:55，10:03 醒来补跑
    report = engine.run_daily(utc(2026, 12, 7, 10, 3))
    assert [s["message"].splitlines()[0] for s in notifier.sent] == ["已经开始 3 分钟了（今天（周一）10:00）"]
    assert report.sent_now == ["Rush 放票"]


def test_reminder_already_sent_by_always_mode_is_not_booked(config_dir, tmp_path):
    engine, notifier, _, state = make(config_dir, tmp_path)
    trig = triggers_between(engine.config.reminders, utc(2026, 12, 7, 9, 0), utc(2026, 12, 7, 10, 0))[0]
    state.mark_sent(trig.key, utc(2026, 12, 6, 21, 0))
    engine.run_daily(utc(2026, 12, 6, 22, 0))
    assert [s["at"] for s in notifier.scheduled] == [utc(2026, 12, 8, 9, 55)]


def test_failed_booking_is_reported_and_retried(config_dir, tmp_path):
    engine, notifier, _, _ = make(config_dir, tmp_path, notifier=FakeNotifier(fail_times=1))
    report = engine.run_daily(utc(2026, 12, 6, 22, 0))
    assert report.failures == 1 and not report.ok
    assert len(notifier.scheduled) == 1
    report2 = engine.run_daily(utc(2026, 12, 6, 23, 0))  # 一小时后再跑：补上没成功的那条
    assert report2.ok and len(notifier.scheduled) == 2


def test_checks_every_watcher_even_before_interval(config_dir, tmp_path):
    pages = [FetchResult(200, "<p>Sold out</p>"), FetchResult(200, "<p>Book now</p>")]
    engine, notifier, fetcher, _ = make(config_dir, tmp_path, reminders="", watchers=WATCHERS, pages=pages)
    engine.run_daily(utc(2026, 12, 6, 22, 0))
    report = engine.run_daily(utc(2026, 12, 6, 22, 5))  # 6 小时的间隔没到也查（按按钮时）
    assert len(fetcher.calls) == 2
    assert report.watchers_checked == 1
    assert report.watcher_notes == ["某剧余票：有新消息，已经单独推送"]
    assert [s["title"] for s in notifier.sent] == ["某剧余票"]


def test_summary_text():
    report = DailyReport(booked=[(utc(2026, 12, 7, 9, 55), "TodayTix Rush 10:00 放票")], watchers_checked=4)
    title, body = render_summary(report, utc(2026, 12, 6, 22, 0))
    assert title == "抢票助手每日检查"
    assert body.splitlines() == [
        "网页：4 个都查过了，没有新消息。",
        "已预约的提醒（接下来两天，到点由 ntfy 推送）：",
        "· 明天（周一）09:55 TodayTix Rush 10:00 放票",
    ]
    failed = DailyReport(watchers_checked=1, watcher_notes=["某剧：打不开（HTTP 403）"], failures=1)
    lines = render_summary(failed, utc(2026, 12, 6, 22, 0))[1].splitlines()
    assert lines == [
        "网页：查了 1 个。",
        "· 某剧：打不开（HTTP 403）",
        "接下来两天没有提醒。",
        "有 1 项没成功（多半是网络问题），下次运行时会再试。",
    ]


def test_delivered_bookings_are_cleared_after_a_day(config_dir, tmp_path):
    engine, _, _, state = make(config_dir, tmp_path)
    engine.run_daily(utc(2026, 12, 6, 22, 0))
    assert len(state.bookings()) == 2
    engine.run_daily(utc(2026, 12, 8, 12, 0))
    remaining = {datetime.fromisoformat(rec["fire_at"]) for rec in state.bookings().values()}
    assert utc(2026, 12, 7, 9, 55) not in remaining  # 送达超过一天，记录清掉
    assert utc(2026, 12, 8, 9, 55) in remaining  # 才送达两小时，先留着
    # 又预约了接下来两天的
    assert {utc(2026, 12, 9, 9, 55), utc(2026, 12, 10, 9, 55)} <= remaining
    assert max(remaining) - utc(2026, 12, 8, 12, 0) <= timedelta(hours=48)


@pytest.fixture
def broken_config(config_dir, tmp_path, monkeypatch):
    """reminders.toml 写错了；cmd_daily 用临时文件夹，推送进 FakeNotifier。"""
    (config_dir / "reminders.toml").write_text("[[reminder]\n", encoding="utf-8")
    notifier = FakeNotifier(fail_times=1)  # 第一次推送失败（比如断网）
    monkeypatch.setattr(cli, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(cli, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(cli, "LOCK_FILE", tmp_path / "ticketbot.lock")
    monkeypatch.setattr(cli, "_setup_logging", lambda console: None)
    monkeypatch.setattr(cli, "Notifier", lambda server, topic: notifier)
    return notifier


def test_background_run_warns_about_config_error_once_a_day(broken_config, monkeypatch, capsys):
    notifier = broken_config
    clock = iter([utc(2026, 12, 7, 14, 5), utc(2026, 12, 7, 14, 10), utc(2026, 12, 7, 14, 15),
                  utc(2026, 12, 7, 22, 0)])
    monkeypatch.setattr(cli, "now_utc", lambda: next(clock))
    args = cli.build_parser().parse_args(["daily", "--if-due"])
    assert cli.cmd_daily(args) == 2  # 14:05 发现了，但推送失败：不记下来
    assert notifier.sent == []
    assert cli.cmd_daily(args) == 2  # 14:10 再试：推送成功
    assert [m["title"] for m in notifier.sent] == ["配置文件有错"]
    assert "reminders.toml" in notifier.sent[0]["message"] and notifier.sent[0]["priority"] == "high"
    assert cli.cmd_daily(args) == 2  # 14:15 还是同一个错误：不重复推送
    assert len(notifier.sent) == 1
    assert cli.cmd_daily(args) == 2  # 22:00 到了每天的运行时间还没改好：再推一次
    assert len(notifier.sent) == 2
    assert capsys.readouterr().err.count("配置文件有错") == 3  # 写进 service-errors.log 的也不重复


def test_manual_run_shows_config_error_on_screen(broken_config, capsys):
    assert cli.cmd_daily(cli.build_parser().parse_args(["daily"])) == 2
    assert broken_config.sent == []
    assert "配置文件有错" in capsys.readouterr().err
