"""程序自己的运行记录（data/state.json）：发过哪些提醒、每个监控上次的结果。"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .timeutil import parse_iso

log = logging.getLogger("ticketbot")
KEEP_SENT_DAYS = 14


class State:
    def __init__(self, path: Path | None):
        """path 为 None 时只放在内存里，不写文件（试跑用）。"""
        self.path = path
        self.data: dict[str, Any] = {"version": 1, "last_tick": None, "sent": {}, "watchers": {}}
        if path is not None and path.exists():
            self._load(path)

    def _load(self, path: Path) -> None:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("内容不是 JSON 对象")
        except (ValueError, UnicodeDecodeError) as e:
            broken = path.with_name(f"{path.stem}.broken-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}")
            path.rename(broken)  # 改名留着，不删除
            log.warning("运行记录 %s 读不了（%s），已改名为 %s，重新开始记录", path.name, e, broken.name)
            return
        self.data.update(loaded)
        if not isinstance(self.data.get("sent"), dict):
            self.data["sent"] = {}
        if not isinstance(self.data.get("watchers"), dict):
            self.data["watchers"] = {}
        if not isinstance(self.data.get("booked", {}), dict):
            self.data["booked"] = {}

    @property
    def last_tick(self) -> datetime | None:
        return parse_iso(self.data.get("last_tick"))

    @last_tick.setter
    def last_tick(self, value: datetime) -> None:
        self.data["last_tick"] = value.isoformat()

    def was_sent(self, key: str) -> bool:
        return key in self.data["sent"]

    def mark_sent(self, key: str, now: datetime) -> None:
        self.data["sent"][key] = now.isoformat()

    def unmark_sent(self, key: str) -> None:
        self.data["sent"].pop(key, None)

    def bookings(self) -> dict[str, dict[str, Any]]:
        """已经预约在 ntfy 上的提醒：预约编号 → {key, fire_at, title, fingerprint}。"""
        return self.data.setdefault("booked", {})

    def watcher(self, watcher_id: str) -> dict[str, Any]:
        return self.data["watchers"].setdefault(watcher_id, {})

    def prune(self, now: datetime) -> None:
        """“已发”记录只留两周，够用来防止重复。"""
        cutoff = now - timedelta(days=KEEP_SENT_DAYS)
        sent = self.data["sent"]
        for key in [k for k, v in sent.items() if (parse_iso(v) or now) < cutoff]:
            del sent[key]

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)  # 先写临时文件再换上，断电也不会写坏
