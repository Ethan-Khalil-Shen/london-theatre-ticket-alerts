"""用 ntfy 把通知推到手机（https://ntfy.sh）：马上推送，或者预约到某个时间再由 ntfy 服务器推送。"""

from __future__ import annotations

import logging
import time
from datetime import datetime

import httpx

from .timeutil import LONDON

log = logging.getLogger("ticketbot")

PRIORITY_NUM = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}


class Notifier:
    def __init__(self, server: str, topic: str, *, dry_run: bool = False,
                 client: httpx.Client | None = None, retries: int = 2):
        self.update(server, topic)
        self.dry_run = dry_run
        self.retries = retries
        self._client = client

    def update(self, server: str, topic: str) -> None:
        self.server = server.rstrip("/")
        self.topic = topic

    def build_payload(self, title: str, message: str, *, url: str | None = None,
                      priority: str = "default", tags: tuple[str, ...] = ()) -> dict:
        payload: dict = {
            "topic": self.topic,
            "title": title,
            "message": message,
            "priority": PRIORITY_NUM.get(priority, 3),
        }
        if tags:
            payload["tags"] = list(tags)
        if url:
            payload["click"] = url  # 点通知直接打开链接
            payload["actions"] = [{"action": "view", "label": "打开链接", "url": url}]
        return payload

    def send(self, title: str, message: str, *, url: str | None = None,
             priority: str = "default", tags: tuple[str, ...] = ()) -> bool:
        """推送一条通知，成功返回 True。"""
        payload = self.build_payload(title, message, url=url, priority=priority, tags=tags)
        if self.dry_run:
            print(f"[试跑，没有真的推送] {title}\n{message}" + (f"\n{url}" if url else ""))
            return True
        return self._request("POST", self.server + "/", payload, f"已推送：{title}")

    def schedule(self, title: str, message: str, *, at: datetime, sequence_id: str, url: str | None = None,
                 priority: str = "default", tags: tuple[str, ...] = ()) -> bool:
        """预约推送：ntfy 服务器到 at 这个时间才推到手机（最少提前 10 秒，最多 3 天）。

        用同一个 sequence_id 再预约一次，会替换掉原来那条；cancel(sequence_id) 可以撤销。
        """
        payload = self.build_payload(title, message, url=url, priority=priority, tags=tags)
        payload["delay"] = str(int(at.timestamp()))
        payload["sequence_id"] = sequence_id
        when = f"{at.astimezone(LONDON):%m-%d %H:%M}"
        if self.dry_run:
            print(f"[试跑，没有真的预约] {when} 推送：{title}\n{message}")
            return True
        return self._request("POST", self.server + "/", payload, f"已预约（{when}）：{title}")

    def cancel(self, sequence_id: str) -> bool:
        """撤销还没送达的预约推送。ntfy 上找不到这条（比如已经撤销过）也算成功。"""
        if self.dry_run:
            print(f"[试跑，没有真的撤销] 预约 {sequence_id}")
            return True
        return self._request("DELETE", f"{self.server}/{self.topic}/{sequence_id}", None,
                             f"已撤销预约：{sequence_id}", ok_404=True)

    def _request(self, method: str, url: str, payload: dict | None, done: str, *, ok_404: bool = False) -> bool:
        client = self._client or httpx.Client(timeout=15)
        try:
            for attempt in range(1, self.retries + 1):
                try:
                    r = client.request(method, url, json=payload)
                except httpx.HTTPError as e:
                    log.warning("推送失败（%s），第 %d 次", type(e).__name__, attempt)
                else:
                    if r.status_code == 200 or (ok_404 and r.status_code == 404):
                        log.info("%s", done)
                        return True
                    log.warning("推送失败（HTTP %d）：%s", r.status_code, r.text[:200])
                    if 400 <= r.status_code < 500 and r.status_code != 429:
                        return False
                if attempt < self.retries:
                    time.sleep(2 * attempt)
            return False
        finally:
            if self._client is None:
                client.close()
