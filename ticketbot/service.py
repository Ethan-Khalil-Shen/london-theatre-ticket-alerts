"""Mac 后台服务（launchd），关掉终端、VS Code 都不影响。有两种：

- 每天定时（默认）：每天 settings.toml 里 daily_time 那个时间（英国时间）运行一次 `ticketbot daily`，
  查网页、把接下来两天的提醒预约到 ntfy、推送汇总。launchd 每 5 分钟叫一次，程序自己判断该不该跑
  （没到时间的话 0.1 秒就退出），所以 Mac 换了时区也按英国时间；Mac 睡着错过了，醒来后几分钟内补跑；
  登录 Mac 时也会检查一次。某一次没全部成功，一小时后再试。
- 一直运行（install --always）：一直开着 `ticketbot run`，出错退出会自动重开。

只有一个文件放在项目文件夹外面：~/Library/LaunchAgents/local.ticketbot.plist（2026-12-06 用户同意）。
安装时如果已经有一个内容不同的同名文件，不覆盖；卸载时把它移到废纸篓，不直接删除。
卸载时还会撤销已经预约在 ntfy 上、还没推送的提醒，不然换到 Windows 或一直运行的版本，同一条会推送两遍。
"""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
from collections.abc import Callable
from datetime import time
from pathlib import Path
from typing import Any

from .config import ConfigError, load_config, load_settings
from .daily import RETRY_AFTER, already_ran, is_due, last_slot, next_slot
from .engine import cancel_bookings, pending_bookings
from .lock import AlreadyRunning, SingleInstance
from .notify import Notifier
from .paths import CONFIG_DIR, LOCK_FILE, LOG_DIR, ROOT, STATE_FILE
from .state import State
from .timeutil import fmt_london, now_utc, parse_iso

LABEL = "local.ticketbot"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
VENV_PYTHON = ROOT / ".venv" / "bin" / "python"
ERROR_LOG = LOG_DIR / "service-errors.log"
RESTART_DELAY_SECONDS = 60  # 一直运行的版本：出错退出后，隔多久重开
CHECK_EVERY_MINUTES = 5  # 每天定时的版本：launchd 隔多久叫一次程序，看时间到没到
TRASH = "/usr/bin/trash"
MODE_DAILY = "daily"
MODE_ALWAYS = "always"
MODE_NAMES = {MODE_DAILY: "每天定时运行的版本", MODE_ALWAYS: "一直运行的版本"}


def build_plist(mode: str = MODE_DAILY, root: Path = ROOT, python: Path = VENV_PYTHON,
                error_log: Path = ERROR_LOG) -> dict[str, object]:
    """launchd 的配置。"""
    plist: dict[str, object] = {
        "Label": LABEL,
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "StandardOutPath": "/dev/null",  # 正常的运行记录由程序自己写在 logs/ 里
        "StandardErrorPath": str(error_log),
    }
    if mode == MODE_ALWAYS:
        plist["ProgramArguments"] = [str(python), "-m", "ticketbot", "run", "--keep-awake"]
        plist["KeepAlive"] = {"SuccessfulExit": False}  # 出错退出才重开；正常停止（退出码 0）不重开
        plist["ThrottleInterval"] = RESTART_DELAY_SECONDS
    else:
        plist["ProgramArguments"] = [str(python), "-m", "ticketbot", "daily", "--if-due"]
        # 每 5 分钟叫一次（:00、:05……:55），程序自己判断该不该跑
        plist["StartCalendarInterval"] = [{"Minute": m} for m in range(0, 60, CHECK_EVERY_MINUTES)]
    return plist


def installed_mode() -> str | None:
    """已经装好的是哪个版本：daily / always；没装返回 None，看不懂返回 "unknown"。"""
    try:
        data = plistlib.loads(PLIST_PATH.read_bytes())
    except FileNotFoundError:
        return None
    except Exception:
        return "unknown"
    if "StartCalendarInterval" in data:
        return MODE_DAILY
    if "KeepAlive" in data:
        return MODE_ALWAYS
    return "unknown"


def _daily_time() -> time:
    try:
        return load_config(CONFIG_DIR).settings.daily_time
    except ConfigError:
        return time(22, 0)


def _daily_record() -> dict[str, Any]:
    """运行记录里“每天运行”那一段（只读，不改文件）。"""
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    record = data.get("daily") if isinstance(data, dict) else None
    return record if isinstance(record, dict) else {}


def parse_info(text: str) -> dict[str, str]:
    """从 launchctl print 的输出里取 state、pid、last exit code、runs（各取第一次出现的那行）。"""
    info: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.strip().partition(" = ")
        if sep and key in ("state", "pid", "last exit code", "runs") and key not in info:
            info[key] = value
    return info


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _target() -> str:
    return f"{_domain()}/{LABEL}"


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _why(res: subprocess.CompletedProcess[str]) -> str:
    return (res.stderr or res.stdout).strip() or f"退出码 {res.returncode}"


def _info() -> dict[str, str] | None:
    """后台服务的状态；没有加载时返回 None。"""
    res = _launchctl("print", _target())
    return parse_info(res.stdout) if res.returncode == 0 else None


def _lock_held() -> bool:
    """现在有没有抢票助手在运行（不管是后台服务还是终端里开的）。"""
    try:
        SingleInstance(LOCK_FILE).acquire().release()
    except AlreadyRunning:
        return True
    return False


def _bootstrap() -> int:
    res = _launchctl("bootstrap", _domain(), str(PLIST_PATH))
    if res.returncode != 0:
        print(f"加载后台服务失败：{_why(res)}\n"
              "如果在「系统设置 → 通用 → 登录项」里关掉了它，要先在那里打开。")
        return 1
    return 0


def install(always: bool = False) -> int:
    if sys.platform != "darwin":
        print("后台服务只能在 Mac 上用。Windows 的开机运行等搬过去时再做。")
        return 1
    if not VENV_PYTHON.exists():
        print("还没安装，请先运行 ./setup.sh")
        return 1
    mode = MODE_ALWAYS if always else MODE_DAILY
    content = plistlib.dumps(build_plist(mode))
    if PLIST_PATH.exists():
        if PLIST_PATH.read_bytes() != content:
            current = MODE_NAMES.get(installed_mode() or "", "另一个版本")
            print(f"已经装了{current}（{PLIST_PATH}），和这次要装的{MODE_NAMES[mode]}不一样。"
                  "为了不覆盖它，这次不安装。\n"
                  "要换的话，先运行 ./run.sh service uninstall（会把旧文件移到废纸篓），再安装。")
            return 1
    else:
        PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
        PLIST_PATH.write_bytes(content)
        print(f"已写入配置文件：{PLIST_PATH}")
    if _info() is not None:
        print("后台服务已经加载了。用 ./run.sh service status 看运行情况。")
        return 0
    busy = _lock_held()
    if _bootstrap() != 0:
        return 1
    if mode == MODE_DAILY:
        print(f"后台服务已安装：每天 {_daily_time():%H:%M}（英国时间）运行一次，"
              "查网页、把接下来两天的提醒预约到 ntfy、推送一条汇总。\n"
              "最近该跑的那一次如果还没跑，现在就会补跑；以后登录 Mac 时也会检查一遍。")
    else:
        print("后台服务已安装：现在开始运行，以后每次登录 Mac 都会自动启动。")
        if busy:
            print(f"终端里还开着一个抢票助手。后台服务会等它停下再接手（每 {RESTART_DELAY_SECONDS} 秒试一次）。")
    print("用 ./run.sh service status 看运行情况。")
    return 0


def uninstall() -> int:
    if _info() is not None:
        res = _launchctl("bootout", _target())
        if res.returncode != 0:
            print(f"停止后台服务失败：{_why(res)}")
            return 1
        print("后台服务已停止。")
    if not _cancel_bookings():
        return 1
    if PLIST_PATH.exists():
        try:
            res = subprocess.run([TRASH, str(PLIST_PATH)], capture_output=True, text=True)
        except OSError as e:
            print(f"没能把配置文件移到废纸篓（{e}），文件还在原处：{PLIST_PATH}")
            return 1
        if res.returncode != 0:
            print(f"没能把配置文件移到废纸篓（{_why(res)}），文件还在原处：{PLIST_PATH}")
            return 1
        print(f"配置文件已移到废纸篓：{PLIST_PATH.name}")
    print("后台服务已卸载。以后要用，再运行 ./run.sh service install。")
    return 0


def _cancel_bookings() -> bool:
    """撤销每天定时的版本预约在 ntfy 上、还没推送的提醒。撤销完了（或者本来就没有）返回 True。"""
    try:
        lock = SingleInstance(LOCK_FILE).acquire()
    except AlreadyRunning:
        print("抢票助手正在运行（终端里或者另一个后台任务），先停掉它，再运行一次 ./run.sh service uninstall。")
        return False
    try:
        state = State(STATE_FILE)
        now = now_utc()
        if not pending_bookings(state, now):
            return True
        try:
            settings = load_settings(CONFIG_DIR)
        except ConfigError as e:
            print(f"ntfy 上还有预约的提醒，但配置文件有错，没法撤销：{e}")
            print("改好以后再运行一次 ./run.sh service uninstall。")
            return False
        cancelled, failed = cancel_bookings(state, Notifier(settings.ntfy_server, settings.ntfy_topic), now)
        state.save()
        if cancelled:
            print(f"已撤销 ntfy 上 {cancelled} 条还没推送的预约提醒。")
        if failed:
            print(f"还有 {failed} 条预约没撤销成功（可能是断网），配置文件先不移走。"
                  "稍后再运行一次 ./run.sh service uninstall。")
            return False
        return True
    finally:
        lock.release()


def start() -> int:
    daily = installed_mode() == MODE_DAILY
    if _info() is None:
        if not PLIST_PATH.exists():
            print("后台服务还没安装。安装：./run.sh service install")
            return 1
        if _bootstrap() != 0:
            return 1
    elif daily:
        print("后台服务已经开着了。想马上运行一次，用 ./run.sh daily。")
        return 0
    else:
        res = _launchctl("kickstart", _target())
        if res.returncode != 0:
            print(f"启动失败：{_why(res)}")
            return 1
    if daily:
        print(f"后台服务已开启：每天 {_daily_time():%H:%M}（英国时间）运行一次；最近该跑的那一次如果还没跑，现在就会补跑。")
    else:
        print("后台服务已开始运行。")
    return 0


def stop() -> int:
    info = _info()
    if info is None:
        print("后台服务没有加载，本来就没在运行。")
        return 0
    if installed_mode() == MODE_DAILY:
        res = _launchctl("bootout", _target())
        if res.returncode != 0:
            print(f"暂停失败：{_why(res)}")
            return 1
        print("后台服务已暂停：到下次登录 Mac，或者运行 ./run.sh service start 之前，不会自动运行。")
        return 0
    if info.get("state") != "running":
        print("后台服务本来就没在运行。")
        return 0
    res = _launchctl("kill", "SIGTERM", _target())
    if res.returncode != 0:
        print(f"暂停失败：{_why(res)}")
        return 1
    print("后台服务已暂停。下次登录 Mac，或者运行 ./run.sh service start 时再开始。")
    return 0


def restart() -> int:
    if installed_mode() == MODE_DAILY:
        print("每天定时运行的版本不用重新启动。想马上运行一次，用 ./run.sh daily。")
        return 0
    if _info() is None:
        return start()
    res = _launchctl("kickstart", "-k", _target())
    if res.returncode != 0:
        print(f"重新启动失败：{_why(res)}")
        return 1
    print("后台服务已重新启动。")
    return 0


def status() -> int:
    info = _info()
    if info is None:
        if PLIST_PATH.exists():
            print("后台服务装了，但现在没有加载。运行 ./run.sh service start 或者重新登录 Mac 就会开始。")
        else:
            print("后台服务没有安装。安装：./run.sh service install")
        return 1
    log_hint = f"运行日志在 logs/ 文件夹；后台服务启动出错时，报错写在 {ERROR_LOG.relative_to(ROOT)}。"
    if installed_mode() == MODE_DAILY:
        at, now, record = _daily_time(), now_utc(), _daily_record()
        print(f"后台服务已安装：每天 {at:%H:%M}（英国时间）运行一次。")
        if info.get("state") == "running":
            print("现在正在运行。")
        last_run = parse_iso(record.get("last_run_at"))
        if last_run is None:
            print("还没有运行过。")
        else:
            print(f"上次运行：{fmt_london(last_run, now)}，{record.get('last_result', '')}")
        slot = last_slot(now, at)
        if already_ran(record, slot):
            print(f"下次运行：{fmt_london(next_slot(now, at), now)}（Mac 那时睡着的话，醒来后补跑）")
        elif is_due(record, slot, now) or last_run is None:
            print("最近该跑的那一次还没跑，几分钟内会补跑（Mac 醒着的话）。")
        else:
            print(f"上次没全部成功，{fmt_london(last_run + RETRY_AFTER, now)} 左右再试。")
        try:
            load_config(CONFIG_DIR)
        except ConfigError as e:
            print(f"配置文件有错，改好之前每天的检查不会运行：{e}")
        print(log_hint)
        return 0
    running = info.get("state") == "running"
    if running:
        print(f"后台服务（一直运行的版本）正在运行（进程号 {info.get('pid', '?')}）。")
    else:
        print(f"后台服务（一直运行的版本）没在运行。上次退出码：{info.get('last exit code', '?')}")
    print(log_hint)
    return 0 if running else 1


ACTIONS: dict[str, Callable[[], int]] = {
    "install": install,
    "status": status,
    "start": start,
    "stop": stop,
    "restart": restart,
    "uninstall": uninstall,
}
