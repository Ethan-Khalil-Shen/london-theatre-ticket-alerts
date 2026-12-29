"""命令行入口：python -m ticketbot [run | daily | upcoming | check | test-notify | validate | service]"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import subprocess
import sys
import threading
from datetime import datetime, time
from pathlib import Path

from . import __version__
from .config import Config, ConfigError, Settings, load_config, load_settings
from .daily import is_due, last_slot, render_summary
from .engine import Engine
from .lock import AlreadyRunning, SingleInstance
from .notify import Notifier
from .paths import CONFIG_DIR, LOCK_FILE, LOG_DIR, PRICE_HISTORY_FILE, STATE_FILE
from .reminders import event_word, fmt_lead, upcoming
from .service import ACTIONS as SERVICE_ACTIONS
from .service import install as service_install
from .state import State
from .timeutil import LONDON, fmt_london, now_utc
from .watchers import Fetcher, fmt_price

TICK_SECONDS = 20
CAFFEINATE = Path("/usr/bin/caffeinate")
log = logging.getLogger("ticketbot")


def _setup_logging(console: bool) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        logging.FileHandler(LOG_DIR / f"ticketbot-{datetime.now():%Y-%m}.log", encoding="utf-8")
    ]
    if console:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def _load() -> Config | None:
    try:
        return load_config(CONFIG_DIR)
    except ConfigError as e:
        print(f"配置文件有错：{e}", file=sys.stderr)
        return None


def _keep_awake() -> subprocess.Popen[bytes] | None:
    """Mac：程序运行期间不让电脑因为闲置而睡眠（合上盖子仍然会睡）。程序一退出就自动失效。"""
    if sys.platform != "darwin" or not CAFFEINATE.exists():
        return None
    try:
        proc = subprocess.Popen([str(CAFFEINATE), "-i", "-w", str(os.getpid())])
    except OSError as e:
        log.warning("没能阻止电脑闲置睡眠：%s", e)
        return None
    log.info("运行期间电脑不会因为闲置而睡眠（合上盖子仍然会睡）")
    return proc


def _stop_keep_awake(proc: subprocess.Popen[bytes]) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def cmd_run(args: argparse.Namespace) -> int:
    _setup_logging(console=True)
    try:
        lock = SingleInstance(LOCK_FILE).acquire()
    except AlreadyRunning:
        print("抢票助手已经在运行了（另一个窗口或者后台服务），这次不重复启动。", file=sys.stderr)
        return 1
    cfg = _load()
    if cfg is None:
        lock.release()
        return 2

    notifier = Notifier(cfg.settings.ntfy_server, cfg.settings.ntfy_topic, dry_run=args.dry_run)
    fetcher = Fetcher(cfg.settings.user_agent)
    state = State(STATE_FILE)
    engine = Engine(CONFIG_DIR, state, notifier, fetcher, history_file=PRICE_HISTORY_FILE, config=cfg)
    awake = _keep_awake() if getattr(args, "keep_awake", False) else None

    stop = threading.Event()

    def _stop(signum, frame):  # noqa: ARG001
        stop.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    n_rem = sum(r.enabled for r in cfg.reminders)
    n_watch = sum(w.enabled for w in cfg.watchers)
    log.info("抢票助手 v%s 已启动：%d 条提醒，%d 个网页监控（按 Ctrl+C 停止）", __version__, n_rem, n_watch)
    if cfg.settings.notify_on_start:
        notifier.send("抢票助手已启动", f"{n_rem} 条提醒、{n_watch} 个网页监控在运行。",
                      priority="low", tags=("white_check_mark",))
    try:
        while not stop.is_set():
            try:
                engine.tick(now_utc())
            except Exception:
                log.exception("这一轮出错了，%d 秒后继续", TICK_SECONDS)
            stop.wait(TICK_SECONDS)
    finally:
        try:
            state.save()
        finally:
            fetcher.close()
            if awake is not None:
                _stop_keep_awake(awake)
            lock.release()
            log.info("抢票助手已停止")
    return 0


def cmd_daily(args: argparse.Namespace) -> int:
    """每天运行一次：补发刚错过的、预约接下来两天的提醒，查一遍网页，推送一条汇总。"""
    _setup_logging(console=False)
    now = now_utc()
    try:
        cfg = load_config(CONFIG_DIR)
    except ConfigError as e:
        if args.if_due:  # 后台服务：屏幕上没人看，改成推送
            _warn_config_error(e, now)
        else:
            print(f"配置文件有错：{e}", file=sys.stderr)
        return 2
    if args.dry_run:
        return _daily_dry_run(cfg, now)
    slot = last_slot(now, cfg.settings.daily_time)
    if args.if_due and not is_due(State(STATE_FILE).data.get("daily"), slot, now):
        return 0
    try:
        lock = SingleInstance(LOCK_FILE).acquire()
    except AlreadyRunning:
        print("抢票助手正在运行（另一个窗口或者后台服务），这次不运行。", file=sys.stderr)
        return 1
    fetcher = Fetcher(cfg.settings.user_agent)
    try:
        state = State(STATE_FILE)
        if args.if_due and not is_due(state.data.get("daily"), slot, now):
            return 0
        notifier = Notifier(cfg.settings.ntfy_server, cfg.settings.ntfy_topic)
        engine = Engine(CONFIG_DIR, state, notifier, fetcher, history_file=PRICE_HISTORY_FILE, config=cfg)
        log.info("每日运行开始")
        report = engine.run_daily(now)
        title, body = render_summary(report, now)
        ok = notifier.send(title, body, priority="low", tags=("white_check_mark",)) and report.ok
        record = state.data.setdefault("daily", {})
        record.pop("config_error", None)  # 配置能读了，之前报过的错不用再记着
        record["last_run_at"] = now.isoformat()
        record["last_result"] = "正常" if ok else "有几项没成功，下次运行会再试"
        if ok:  # 没成功就不记这一次，后台服务一小时后会再试
            record["last_slot"] = slot.isoformat()
        state.save()
        log.info("每日运行结束：%s", record["last_result"])
        print(body)
        return 0 if ok else 1
    finally:
        fetcher.close()
        lock.release()


def _warn_config_error(err: ConfigError, now: datetime) -> None:
    """后台服务读配置出错：推送一条「配置文件有错」，并写进 logs/service-errors.log。
    没有一直开着的程序替你发现，不推送的话每天的检查会悄悄停掉。后台服务每 5 分钟叫一次程序，
    所以同一个错误只报一次；到了每天的运行时间还没改好，再报一次。"""
    try:
        settings: Settings | None = load_settings(CONFIG_DIR)
    except ConfigError:
        settings = None  # settings.toml 本身有错，拿不到 ntfy 设置，只能写日志
    try:
        lock = SingleInstance(LOCK_FILE).acquire()
    except AlreadyRunning:
        return
    try:
        state = State(STATE_FILE)
        record = state.data.setdefault("daily", {})
        at = settings.daily_time if settings is not None else time(22, 0)
        seen = [last_slot(now, at).isoformat(), str(err)]
        if record.get("config_error") == seen:
            return
        log.error("配置文件有错，这次不运行：%s", err)
        print(f"{fmt_london(now)} 配置文件有错，这次不运行：{err}", file=sys.stderr)
        sent = settings is not None and Notifier(settings.ntfy_server, settings.ntfy_topic).send(
            "配置文件有错", f"{err}\n改好之前，每天的检查不会运行（已经预约的提醒照常推送）。"
            "改完可以运行 ./run.sh validate 检查。", priority="high", tags=("warning",))
        if sent or settings is None:  # 推送没成功（比如断网）就不记，5 分钟后再试
            record["config_error"] = seen
            state.save()
    finally:
        lock.release()


def _daily_dry_run(cfg: Config, now: datetime) -> int:
    """试跑：照常查网页、算出要预约哪些提醒，但不推送、不预约，也不改运行记录。"""
    state = State(STATE_FILE)
    state.path = None  # 只在内存里，不保存
    notifier = Notifier(cfg.settings.ntfy_server, cfg.settings.ntfy_topic, dry_run=True)
    fetcher = Fetcher(cfg.settings.user_agent)
    try:
        report = Engine(CONFIG_DIR, state, notifier, fetcher, config=cfg).run_daily(now)
    finally:
        fetcher.close()
    title, body = render_summary(report, now)
    print(f"[试跑，没有真的推送] {title}\n{body}")
    return 0


def cmd_upcoming(args: argparse.Namespace) -> int:
    cfg = _load()
    if cfg is None:
        return 2
    now = now_utc()
    trigs = upcoming(cfg.reminders, now, days=args.days)
    if not trigs:
        print(f"接下来 {args.days} 天没有要发的提醒。")
        return 0
    print(f"接下来 {args.days} 天要发的提醒（伦敦时间，共 {len(trigs)} 条）：")
    for t in trigs:
        start = t.event_at.astimezone(LONDON)
        print(f"  {fmt_london(t.fire_at, now)}  {t.reminder.title}  [{fmt_lead(t.lead)}，{start:%H:%M} {event_word(t.reminder)}]")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    _setup_logging(console=False)
    cfg = _load()
    if cfg is None:
        return 2
    watchers = [w for w in cfg.watchers if args.id is None or w.id == args.id]
    if args.id and not watchers:
        print(f"watchers.toml 里没有 id 为 {args.id} 的监控。")
        return 1
    if not watchers:
        print("watchers.toml 里还没有监控。")
        return 0
    notifier = Notifier(cfg.settings.ntfy_server, cfg.settings.ntfy_topic, dry_run=args.dry_run)
    fetcher = Fetcher(cfg.settings.user_agent)
    engine = Engine(CONFIG_DIR, State(None), notifier, fetcher, config=cfg)
    now = now_utc()
    try:
        for w in watchers:
            note = "" if w.enabled else "（已停用，这次只是试跑）"
            print(f"[{w.id}] {w.name}{note}\n  {w.url}")
            res, ev, dec = engine.check_watcher(w, {}, now, notify=args.notify)
            if ev is None:
                print(f"  打不开：{res.error}")
                continue
            print(f"  HTTP {res.status}，" + ("满足条件：" + "；".join(ev.reasons) if ev.matched else "条件暂未满足"))
            if ev.prices:
                print(f"  找到 {len(ev.prices)} 个价格，最低 £{fmt_price(ev.min_price)}")
            if args.notify and dec is not None and dec.notify:
                print("  已推送到手机")
    finally:
        fetcher.close()
    return 0


def cmd_test_notify(args: argparse.Namespace) -> int:
    cfg = _load()
    if cfg is None:
        return 2
    notifier = Notifier(cfg.settings.ntfy_server, cfg.settings.ntfy_topic, dry_run=args.dry_run)
    ok = notifier.send(
        "抢票助手测试通知",
        f"能看到这条，说明手机推送已经连通。\n发送时间：{fmt_london(now_utc())}（伦敦时间）",
        priority="default", tags=("tada",),
    )
    print("已发送，请看手机。" if ok else "发送失败，请检查网络和 config/settings.toml 里的 ntfy 设置。")
    return 0 if ok else 1


def cmd_validate(args: argparse.Namespace) -> int:  # noqa: ARG001
    cfg = _load()
    if cfg is None:
        return 2
    s = cfg.settings
    on_r = sum(r.enabled for r in cfg.reminders)
    on_w = sum(w.enabled for w in cfg.watchers)
    print("配置没问题。")
    print(f"  通知：{s.ntfy_server}/{s.ntfy_topic}")
    print(f"  提醒：{on_r} 条在用，{len(cfg.reminders) - on_r} 条停用")
    print(f"  网页监控：{on_w} 个在用，{len(cfg.watchers) - on_w} 个停用")
    return 0


def cmd_service(args: argparse.Namespace) -> int:
    if args.action == "install":
        return service_install(always=args.always)
    return SERVICE_ACTIONS[args.action]()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ticketbot", description="伦敦音乐剧抢票助手")
    parser.add_argument("--dry-run", action="store_true", help="通知只显示在屏幕上，不真的推送")
    sub = parser.add_subparsers(dest="cmd", metavar="命令")

    def add(name: str, help_text: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                       help="通知只显示在屏幕上，不真的推送")
        return p

    run = add("run", "一直运行：到点提醒 + 定时监控（默认）")
    run.add_argument("--keep-awake", action="store_true", help="运行期间不让 Mac 因为闲置而睡眠（一直运行的后台服务用）")
    daily = add("daily", "运行一次：查网页、预约接下来两天的提醒、推送汇总（每天定时的后台服务用，也可以手动运行）")
    daily.add_argument("--if-due", action="store_true",
                       help="只在到了每天的运行时间、而且这一次还没跑过时才运行（后台服务每小时叫一次）")
    add("upcoming", "列出接下来要发的提醒").add_argument("--days", type=int, default=7, help="看几天（默认 7）")
    check = add("check", "把网页监控立刻跑一遍")
    check.add_argument("--id", help="只跑这一个监控")
    check.add_argument("--notify", action="store_true", help="满足条件时也推送到手机")
    add("test-notify", "发一条测试通知到手机")
    add("validate", "检查配置文件有没有写错")
    service = add("service", "Mac 后台服务：关掉终端也能跑，登录后自动启动")
    service.add_argument("action", choices=list(SERVICE_ACTIONS),
                         help="install 安装并启动、status 看状态、stop 暂停、start 开始、restart 重新启动、uninstall 卸载")
    service.add_argument("--always", action="store_true",
                         help="install 时装成一直运行的版本（默认是每天定时运行一次）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    commands = {
        None: cmd_run, "run": cmd_run, "daily": cmd_daily, "upcoming": cmd_upcoming, "check": cmd_check,
        "test-notify": cmd_test_notify, "validate": cmd_validate, "service": cmd_service,
    }
    return commands[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
