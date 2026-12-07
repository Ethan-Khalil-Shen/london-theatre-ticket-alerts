import os
from datetime import datetime, timedelta, timezone

from conftest import FakeFetcher, FakeNotifier

from ticketbot.engine import ERROR_ALERT_AFTER, Engine
from ticketbot.state import State
from ticketbot.watchers import FetchResult

UTC = timezone.utc

REMINDERS = """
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
interval_minutes = 10
"""


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=UTC)


def make_engine(config_dir, tmp_path, *, notifier=None, pages=None, reminders=REMINDERS, watchers=""):
    (config_dir / "reminders.toml").write_text(reminders, encoding="utf-8")
    (config_dir / "watchers.toml").write_text(watchers, encoding="utf-8")
    notifier = notifier or FakeNotifier()
    fetcher = FakeFetcher(pages or [FetchResult(200, "<p>Sold out</p>")])
    state = State(tmp_path / "data" / "state.json")
    engine = Engine(config_dir, state, notifier, fetcher, history_file=tmp_path / "data" / "history.csv")
    return engine, notifier, fetcher, state


def run_ticks(engine, start, end, step=timedelta(seconds=20)):
    t = start
    while t <= end:
        engine.tick(t)
        t += step


def test_reminder_sent_once(config_dir, tmp_path):
    engine, notifier, _, _ = make_engine(config_dir, tmp_path)
    run_ticks(engine, utc(2026, 12, 4, 9, 50), utc(2026, 12, 4, 10, 5))
    assert [s["title"] for s in notifier.sent] == ["Rush 放票"]
    assert notifier.sent[0]["url"] == "https://example.com/rush"


def test_state_survives_restart(config_dir, tmp_path):
    engine, notifier, _, state = make_engine(config_dir, tmp_path)
    run_ticks(engine, utc(2026, 12, 4, 9, 54), utc(2026, 12, 4, 9, 56))
    assert len(notifier.sent) == 1
    # 重启：新的 Engine 读同一个 state.json，不会再发一次
    notifier2 = FakeNotifier()
    engine2 = Engine(config_dir, State(state.path), notifier2, FakeFetcher([FetchResult(200, "")]))
    run_ticks(engine2, utc(2026, 12, 4, 9, 56, 20), utc(2026, 12, 4, 10, 2))
    assert notifier2.sent == []


def test_failed_push_is_retried(config_dir, tmp_path):
    engine, notifier, _, _ = make_engine(config_dir, tmp_path, notifier=FakeNotifier(fail_times=2))
    run_ticks(engine, utc(2026, 12, 4, 9, 54), utc(2026, 12, 4, 10, 0))
    assert len(notifier.sent) == 1


def test_watcher_notifies_on_transition_only(config_dir, tmp_path):
    pages = [FetchResult(200, "<p>Sold out</p>"), FetchResult(200, "<p>Book now</p>"), FetchResult(200, "<p>Book now</p>")]
    engine, notifier, fetcher, state = make_engine(config_dir, tmp_path, pages=pages, reminders="", watchers=WATCHERS)
    run_ticks(engine, utc(2026, 12, 4, 12, 0), utc(2026, 12, 4, 12, 30), step=timedelta(minutes=1))
    assert len(fetcher.calls) == 4  # 12:00、12:10、12:20、12:30
    assert [s["title"] for s in notifier.sent] == ["某剧余票"]
    assert state.watcher("show")["last_matched"] is True


def test_watcher_backoff_and_single_alert(config_dir, tmp_path):
    engine, notifier, fetcher, state = make_engine(
        config_dir, tmp_path, pages=[FetchResult(403, "", "HTTP 403")], reminders="", watchers=WATCHERS)
    t = utc(2026, 12, 4, 12, 0)
    for _ in range(ERROR_ALERT_AFTER + 2):
        engine.tick(t)
        t = datetime.fromisoformat(state.watcher("show")["next_check_at"])
    assert len(fetcher.calls) == ERROR_ALERT_AFTER + 2
    assert [s["title"] for s in notifier.sent] == ["监控出错：某剧余票"]
    # 间隔越来越长，但不超过 6 小时
    st = state.watcher("show")
    gap = datetime.fromisoformat(st["next_check_at"]) - datetime.fromisoformat(st["last_checked_at"])
    assert timedelta(minutes=10) < gap <= timedelta(hours=6)


def test_settings_change_applies_without_restart(config_dir, tmp_path):
    class UAFetcher(FakeFetcher):
        user_agent = ""

        def set_user_agent(self, ua):
            self.user_agent = ua

    engine, notifier, _, _ = make_engine(config_dir, tmp_path)
    engine.fetcher = UAFetcher([FetchResult(200, "")])
    settings = config_dir / "settings.toml"
    settings.write_text('[ntfy]\ntopic = "new-topic"\n[general]\nuser_agent = "UA-2"\n', encoding="utf-8")
    future = datetime.now().timestamp() + 5
    os.utime(settings, (future, future))
    engine.tick(utc(2026, 12, 4, 9, 0))
    assert notifier.topic == "new-topic"
    assert engine.fetcher.user_agent == "UA-2"


def test_broken_config_keeps_old_and_alerts_once(config_dir, tmp_path):
    engine, notifier, _, _ = make_engine(config_dir, tmp_path)
    bad = config_dir / "reminders.toml"
    bad.write_text("[[reminder]]\nid = \n", encoding="utf-8")
    future = datetime.now().timestamp() + 5
    os.utime(bad, (future, future))
    engine.tick(utc(2026, 12, 4, 9, 0))
    engine.tick(utc(2026, 12, 4, 9, 0, 20))
    assert [s["title"] for s in notifier.sent] == ["配置文件有错"]
    assert engine.config.reminders[0].id == "rush"  # 旧配置还在用
