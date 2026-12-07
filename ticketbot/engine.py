"""主循环的一轮：发到点的提醒、跑到时间的网页监控、保存运行记录。

另有每天定时运行的一次（run_daily）：把接下来两天的提醒预约到 ntfy，再把网页全部查一遍。
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from .config import Config, ConfigError, Watcher, config_mtimes, load_config
from .daily import BOOK_AHEAD, DailyReport
from .notify import Notifier
from .reminders import Trigger, due_triggers, render, triggers_between
from .state import State
from .timeutil import LONDON, parse_iso
from .watchers import Decision, Evaluation, FetchResult, decide, evaluate, fmt_price

log = logging.getLogger("ticketbot")

ERROR_ALERT_AFTER = 3  # 连续打不开几次才推送“监控出错”
MAX_BACKOFF_MINUTES = 360  # 出错后最多隔 6 小时再试
SEND_NOW_WITHIN = timedelta(seconds=60)  # 离推送时间不到 1 分钟的提醒直接发，不预约（ntfy 最少要提前 10 秒）


def _fingerprint(trig: Trigger, title: str, body: str) -> str:
    """预约内容的指纹：标题、正文、链接这些改了，就要重新预约。"""
    rem = trig.reminder
    raw = json.dumps([title, body, rem.url, rem.priority, list(rem.tags), trig.fire_at.isoformat()],
                     ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def pending_bookings(state: State, now: datetime) -> list[str]:
    """ntfy 上还没推送、还来得及撤销的预约编号。"""
    pending = []
    for bid, rec in state.bookings().items():
        fire_at = parse_iso(rec.get("fire_at"))
        if fire_at is not None and fire_at - now >= SEND_NOW_WITHIN:
            pending.append(bid)
    return pending


def cancel_bookings(state: State, notifier: Notifier, now: datetime) -> tuple[int, int]:
    """撤销 ntfy 上还没推送的预约，返回（撤销了几条，没撤销成功几条）。

    卸载每天定时的版本时用：之后没人再管这些预约，换到别的电脑或一直运行的版本，同一条提醒会推送两遍。
    撤销成功的同时去掉“已发”记录：以后在这台电脑上改用一直运行的版本，到时间会照常直接推送。
    """
    booked = state.bookings()
    cancelled = failed = 0
    for bid in pending_bookings(state, now):
        if notifier.cancel(bid):
            state.unmark_sent(str(booked[bid].get("key", "")))
            del booked[bid]
            cancelled += 1
        else:
            failed += 1
    return cancelled, failed


class PageFetcher(Protocol):
    def get(self, url: str) -> FetchResult: ...


class Engine:
    def __init__(self, config_dir: Path, state: State, notifier: Notifier, fetcher: PageFetcher, *,
                 history_file: Path | None = None, config: Config | None = None):
        self.config_dir = config_dir
        self.config = config or load_config(config_dir)
        self._mtimes = config_mtimes(config_dir)
        self.state = state
        self.notifier = notifier
        self.fetcher = fetcher
        self.history_file = history_file
        self._last_config_error: str | None = None

    # ---------- 配置改了就重新读 ----------

    def reload_if_changed(self) -> bool:
        mtimes = config_mtimes(self.config_dir)
        if mtimes == self._mtimes:
            return False
        self._mtimes = mtimes
        try:
            new = load_config(self.config_dir)
        except ConfigError as e:
            msg = str(e)
            log.error("配置文件有错，先继续用旧配置：%s", msg)
            if msg != self._last_config_error:
                self._last_config_error = msg
                self.notifier.send("配置文件有错", f"{msg}\n改好之前，程序继续用旧配置。",
                                   priority="default", tags=("warning",))
            return False
        self._last_config_error = None
        self.config = new
        self.notifier.update(new.settings.ntfy_server, new.settings.ntfy_topic)
        set_ua = getattr(self.fetcher, "set_user_agent", None)
        if set_ua is not None:
            set_ua(new.settings.user_agent)
        log.info("配置已重新读取：%d 条提醒，%d 个网页监控", len(new.reminders), len(new.watchers))
        return True

    # ---------- 每一轮 ----------

    def tick(self, now: datetime) -> None:
        self.reload_if_changed()
        last = self.state.last_tick
        if last is None or last > now:
            last = now - timedelta(seconds=60)
        elif now - last > timedelta(minutes=3):
            log.info("距上次检查过了 %d 分钟（电脑可能休眠过）", (now - last).total_seconds() // 60)
        retry_from = self.process_reminders(last, now)
        self.process_watchers(now)
        # 有提醒没发出去时，下一轮从它之前重新算，这样会重试；已发的有记录，不会重复
        self.state.last_tick = retry_from or now
        self.state.prune(now)
        self.state.save()

    def process_reminders(self, last: datetime, now: datetime,
                          report: DailyReport | None = None) -> datetime | None:
        grace = timedelta(minutes=self.config.settings.late_grace_minutes)
        retry_from: datetime | None = None
        for trig, keys in due_triggers(self.config.reminders, last, now, grace):
            if self.state.was_sent(trig.key):
                continue
            title, body = render(trig, now)
            ok = self.notifier.send(title, body, url=trig.reminder.url,
                                    priority=trig.reminder.priority, tags=trig.reminder.tags)
            if ok:
                for key in keys:
                    self.state.mark_sent(key, now)
                log.info("提醒已发：%s（%s）", trig.reminder.title, trig.key)
                if report is not None:
                    report.sent_now.append(title)
            else:
                cut = trig.fire_at - timedelta(microseconds=1)
                retry_from = cut if retry_from is None else min(retry_from, cut)
                if report is not None:
                    report.failures += 1
        return retry_from

    # ---------- 每天定时运行 ----------

    def run_daily(self, now: datetime) -> DailyReport:
        """后台服务每天运行一次：补发刚错过的提醒，预约接下来两天的提醒，再把网页全部查一遍。"""
        report = DailyReport()
        last = self.state.last_tick
        if last is None or last > now:
            last = now - timedelta(seconds=60)
        retry_from = self.process_reminders(last, now, report)
        self.book_reminders(now, report)
        self.check_all_watchers(now, report)
        self.state.last_tick = retry_from or now
        self.state.prune(now)
        self.state.save()
        return report

    def book_reminders(self, now: datetime, report: DailyReport) -> None:
        """把接下来 BOOK_AHEAD 里的提醒预约到 ntfy：新的预约，内容改了的替换，停用或删掉的撤销。"""
        booked = self.state.bookings()
        wanted: dict[str, tuple[Trigger, str, str, str]] = {}
        for trig in triggers_between(self.config.reminders, now, now + BOOK_AHEAD):
            bid = trig.booking_id
            if bid not in booked and self.state.was_sent(trig.key):
                continue  # 已经直接发过了（比如在终端里一直运行时发的）
            if trig.fire_at - now < SEND_NOW_WITHIN:
                if bid not in booked:
                    self._send_now(trig, now, report)
                continue  # 已经预约的，ntfy 马上就会推送
            title, body = render(trig, trig.fire_at)
            wanted[bid] = (trig, title, body, _fingerprint(trig, title, body))

        for bid, rec in list(booked.items()):
            fire_at = parse_iso(rec.get("fire_at"))
            if fire_at is None or fire_at - now < SEND_NOW_WITHIN:
                if fire_at is None or now - fire_at > timedelta(days=1):
                    del booked[bid]  # 早就送达了，记录可以清掉
                continue
            if bid in wanted:
                continue
            if self.notifier.cancel(bid):
                self.state.unmark_sent(str(rec.get("key", "")))
                del booked[bid]
                report.cancelled += 1
            else:
                report.failures += 1

        for bid, (trig, title, body, fp) in wanted.items():
            rec = booked.get(bid)
            if rec is not None and rec.get("fingerprint") == fp:
                continue
            ok = self.notifier.schedule(title, body, at=trig.fire_at, sequence_id=bid, url=trig.reminder.url,
                                        priority=trig.reminder.priority, tags=trig.reminder.tags)
            if ok:
                booked[bid] = {"key": trig.key, "fire_at": trig.fire_at.isoformat(), "title": title,
                               "fingerprint": fp}
                self.state.mark_sent(trig.key, now)
                report.newly_booked += 1
            else:
                report.failures += 1

        upcoming_bookings = []
        for rec in booked.values():
            fire_at = parse_iso(rec.get("fire_at"))
            if fire_at is not None and fire_at > now:
                upcoming_bookings.append((fire_at, str(rec.get("title", ""))))
        report.booked = sorted(upcoming_bookings)

    def _send_now(self, trig: Trigger, now: datetime, report: DailyReport) -> None:
        title, body = render(trig, now)
        if self.notifier.send(title, body, url=trig.reminder.url,
                              priority=trig.reminder.priority, tags=trig.reminder.tags):
            self.state.mark_sent(trig.key, now)
            report.sent_now.append(title)
        else:
            report.failures += 1

    def check_all_watchers(self, now: datetime, report: DailyReport) -> None:
        """不管检查间隔到没到，把在用的网页监控都查一遍（每天运行、按按钮时用）。"""
        for w in self.config.watchers:
            if not w.enabled:
                continue
            report.watchers_checked += 1
            st = self.state.watcher(w.id)
            try:
                res, ev, dec = self.check_watcher(w, st, now)
            except Exception:
                log.exception("监控 %s 出错", w.id)
                report.watcher_notes.append(f"{w.name}：检查时出错了，详情见日志")
                continue
            if ev is None:
                report.watcher_notes.append(f"{w.name}：打不开（{res.error}）")
            elif dec is not None and dec.notify:
                if st.get("last_hash") == ev.content_hash:
                    report.watcher_notes.append(f"{w.name}：有新消息，已经单独推送")
                else:
                    report.watcher_notes.append(f"{w.name}：有新消息，但推送没成功，下次运行再推")
                    report.failures += 1

    def process_watchers(self, now: datetime) -> None:
        for w in self.config.watchers:
            if not w.enabled:
                continue
            st = self.state.watcher(w.id)
            next_at = parse_iso(st.get("next_check_at"))
            if next_at is not None and now < next_at:
                continue
            try:
                self.check_watcher(w, st, now)
            except Exception:
                log.exception("监控 %s 出错", w.id)
                st["next_check_at"] = (now + timedelta(minutes=w.interval_minutes)).isoformat()

    def check_watcher(self, w: Watcher, st: dict[str, Any], now: datetime, *, notify: bool = True
                      ) -> tuple[FetchResult, Evaluation | None, Decision | None]:
        res = self.fetcher.get(w.url)
        st["last_checked_at"] = now.isoformat()

        if not res.ok:
            errors = int(st.get("errors", 0)) + 1
            st["errors"] = errors
            st["last_error"] = res.error
            wait = min(w.interval_minutes * 2 ** min(errors, 6), MAX_BACKOFF_MINUTES)
            st["next_check_at"] = (now + timedelta(minutes=wait)).isoformat()
            log.warning("监控 %s 打不开页面（%s），%d 分钟后再试", w.id, res.error, wait)
            if notify and errors == ERROR_ALERT_AFTER:
                self.notifier.send(
                    f"监控出错：{w.name}",
                    f"连续 {errors} 次没能打开页面（{res.error}）。程序会隔一段时间再试。"
                    "如果是网站拦截了自动访问，程序不会去绕过，可以改成自己手动查看。",
                    url=w.url, priority="low", tags=("warning",),
                )
            return res, None, None

        if int(st.get("errors", 0)) >= ERROR_ALERT_AFTER:
            log.info("监控 %s 恢复正常", w.id)
        st["errors"] = 0
        st.pop("last_error", None)

        ev = evaluate(w, res.text)
        if ev.prices and self.history_file is not None:
            self._append_history(now, w, ev)
        dec = decide(w, ev, st)
        sent_ok = True
        if dec.notify and notify:
            sent_ok = self.notifier.send(dec.title, dec.message, url=w.url, priority=w.priority, tags=w.tags)
        if sent_ok:  # 没推送成功就不更新记录，下次检查会再推
            if dec.notify and ev.min_price is not None:
                st["last_notified_price"] = ev.min_price
            if not ev.matched:
                st.pop("last_notified_price", None)
            st["last_matched"] = ev.matched
            st["last_hash"] = ev.content_hash
        st["last_min_price"] = ev.min_price
        st["next_check_at"] = (now + timedelta(minutes=w.interval_minutes)).isoformat()
        log.info("监控 %s：%s", w.id, "满足条件" if ev.matched else "条件未满足")
        return res, ev, dec

    def _append_history(self, now: datetime, w: Watcher, ev: Evaluation) -> None:
        assert self.history_file is not None
        is_new = not self.history_file.exists()
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        with self.history_file.open("a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if is_new:
                writer.writerow(["time_london", "watcher_id", "min_price_gbp", "prices_found"])
            writer.writerow([
                now.astimezone(LONDON).isoformat(timespec="seconds"), w.id, fmt_price(ev.min_price), len(ev.prices),
            ])
