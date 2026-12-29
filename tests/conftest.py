from __future__ import annotations

from datetime import time
from pathlib import Path

import pytest

from ticketbot.config import Reminder, Watcher
from ticketbot.watchers import FetchResult

SETTINGS_TOML = """
[ntfy]
server = "https://ntfy.example"
topic = "test-topic"

[general]
notify_on_start = false
late_grace_minutes = 10
"""


def make_reminder(**kw) -> Reminder:
    base = dict(id="r1", title="测试提醒", times=(time(10, 0),), days=frozenset(range(7)), lead_minutes=(5,))
    base.update(kw)
    return Reminder(**base)


def make_watcher(**kw) -> Watcher:
    base = dict(id="w1", name="测试监控", url="https://example.com/show", contains="Book now")
    base.update(kw)
    return Watcher(**base)


class FakeNotifier:
    def __init__(self, fail_times: int = 0):
        self.sent: list[dict] = []
        self.scheduled: list[dict] = []
        self.cancelled: list[str] = []
        self.fail_times = fail_times
        self.server = self.topic = ""

    def update(self, server: str, topic: str) -> None:
        self.server, self.topic = server, topic

    def _fail(self) -> bool:
        if self.fail_times > 0:
            self.fail_times -= 1
            return True
        return False

    def send(self, title, message, *, url=None, priority="default", tags=()):
        if self._fail():
            return False
        self.sent.append({"title": title, "message": message, "url": url, "priority": priority})
        return True

    def schedule(self, title, message, *, at, sequence_id, url=None, priority="default", tags=()):
        if self._fail():
            return False
        self.scheduled.append({"title": title, "message": message, "at": at, "id": sequence_id, "url": url})
        return True

    def cancel(self, sequence_id):
        if self._fail():
            return False
        self.cancelled.append(sequence_id)
        return True


class FakeFetcher:
    def __init__(self, pages: list[FetchResult]):
        self.pages = list(pages)
        self.calls: list[str] = []

    def get(self, url: str) -> FetchResult:
        self.calls.append(url)
        return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    d.mkdir()
    (d / "settings.toml").write_text(SETTINGS_TOML, encoding="utf-8")
    return d
