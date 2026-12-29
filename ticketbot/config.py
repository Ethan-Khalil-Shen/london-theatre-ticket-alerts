"""读取 config/ 里的三个 TOML 配置文件，并检查有没有写错。

错误信息是写给用户看的中文，尽量说清楚是哪个文件、哪一条、哪一项。
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from .timeutil import WEEKDAYS

SETTINGS_FILE = "settings.toml"
SETTINGS_EXAMPLE = "settings.example.toml"  # 放进 GitHub 的模板；settings.toml 存着 topic，只留在本机
REMINDERS_FILE = "reminders.toml"
WATCHERS_FILE = "watchers.toml"
CONFIG_FILES = (SETTINGS_FILE, REMINDERS_FILE, WATCHERS_FILE)

PRIORITIES = ("min", "low", "default", "high", "urgent")
DEFAULT_PRICE_REGEX = r"£\s*(\d+(?:\.\d{1,2})?)"
MIN_WATCH_INTERVAL = 5  # 分钟。查得太勤会给网站添麻烦，也容易被封
MAX_LEAD_MINUTES = 7 * 24 * 60

_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


class ConfigError(Exception):
    """配置文件写错了。"""


@dataclass(frozen=True)
class Settings:
    ntfy_server: str
    ntfy_topic: str
    notify_on_start: bool = True
    late_grace_minutes: int = 10
    user_agent: str = "Mozilla/5.0 (compatible; personal-ticket-watcher/0.1)"
    daily_time: time = time(22, 0)  # 后台服务每天几点运行（英国时间）


@dataclass(frozen=True)
class Reminder:
    id: str
    title: str
    times: tuple[time, ...]
    days: frozenset[int] | None = None  # 0=周一 … 6=周日；用 dates 时为 None
    dates: tuple[date, ...] | None = None
    lead_minutes: tuple[int, ...] = (5,)
    message: str = ""
    url: str | None = None
    priority: str = "high"
    tags: tuple[str, ...] = ("performing_arts",)
    category: str = ""
    start: date | None = None
    end: date | None = None
    exclude_dates: frozenset[date] = frozenset()
    deadline: bool = False  # True：times 是截止时间（比如抽签报名截止），过了就不再补发
    enabled: bool = True


@dataclass(frozen=True)
class Watcher:
    id: str
    name: str
    url: str
    interval_minutes: int = 15
    contains: str | None = None
    not_contains: str | None = None
    css: str | None = None
    price_regex: str | None = None
    max_price: float | None = None
    notify_on_change: bool = False
    message: str = ""
    priority: str = "high"
    tags: tuple[str, ...] = ("ticket",)
    enabled: bool = True


@dataclass(frozen=True)
class Config:
    settings: Settings
    reminders: tuple[Reminder, ...]
    watchers: tuple[Watcher, ...]


# ---------- 通用的取值和检查 ----------


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except FileNotFoundError as e:
        raise ConfigError(f"找不到配置文件 config/{path.name}") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path.name} 格式有错：{e}") from e


def _check_keys(raw: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ConfigError(
            f"{where}：不认识 {', '.join(unknown)}（是不是拼错了？能用的有：{', '.join(sorted(allowed))}）"
        )


def _str(raw: dict[str, Any], key: str, where: str, *, required: bool = False,
         default: str | None = None) -> str | None:
    value = raw.get(key, default)
    if value is None:
        if required:
            raise ConfigError(f"{where}：缺少 {key}")
        return None
    if not isinstance(value, str):
        raise ConfigError(f"{where}：{key} 应该是文字，要用英文双引号括起来")
    value = value.strip()
    if required and not value:
        raise ConfigError(f"{where}：{key} 不能是空的")
    return value


def _url(raw: dict[str, Any], key: str, where: str, *, required: bool = False) -> str | None:
    value = _str(raw, key, where, required=required)
    if not value:
        return None
    if not value.startswith(("https://", "http://")):
        raise ConfigError(f"{where}：{key} 要以 https:// 开头")
    return value


def _bool(raw: dict[str, Any], key: str, where: str, default: bool) -> bool:
    value = raw.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{where}：{key} 只能写 true 或 false（不加引号）")
    return value


def _int(raw: dict[str, Any], key: str, where: str, default: int, *, minimum: int,
         hint: str = "") -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where}：{key} 应该是整数（不加引号）")
    if value < minimum:
        raise ConfigError(f"{where}：{key} 最小是 {minimum}{hint}")
    return value


def _choice(raw: dict[str, Any], key: str, where: str, default: str, choices: tuple[str, ...]) -> str:
    value = _str(raw, key, where, default=default) or default
    if value not in choices:
        raise ConfigError(f"{where}：{key} 只能是 {' / '.join(choices)} 之一")
    return value


def _str_list(raw: dict[str, Any], key: str, where: str, default: tuple[str, ...]) -> tuple[str, ...]:
    value = raw.get(key)
    if value is None:
        return default
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ConfigError(f"{where}：{key} 应该是文字列表，例如 [\"ticket\"]")
    return tuple(x.strip() for x in value if x.strip())


def _date(value: Any, where: str, key: str) -> date:
    if isinstance(value, datetime):
        raise ConfigError(f"{where}：{key} 只写日期，不要带时间")
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            pass
    raise ConfigError(f"{where}：{key} 里的「{value}」不是日期，格式应该像 2027-01-08")


def _opt_date(raw: dict[str, Any], key: str, where: str) -> date | None:
    value = raw.get(key)
    return None if value is None else _date(value, where, key)


def _time(value: Any, where: str) -> time:
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, str):
        m = _TIME_RE.match(value.strip())
        if m and int(m[1]) < 24 and int(m[2]) < 60:
            return time(int(m[1]), int(m[2]))
    raise ConfigError(f"{where}：times 里的「{value}」不是时间，格式应该像 \"10:00\"（24 小时制，伦敦时间）")


def _clock(raw: dict[str, Any], key: str, where: str, default: time) -> time:
    value = raw.get(key)
    if value is None:
        return default
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, str):
        m = _TIME_RE.match(value.strip())
        if m and int(m[1]) < 24 and int(m[2]) < 60:
            return time(int(m[1]), int(m[2]))
    raise ConfigError(f"{where}：{key} 应该像 \"22:00\"（24 小时制，英国时间）")


# ---------- settings.toml ----------


def _parse_settings(raw: dict[str, Any]) -> Settings:
    where = SETTINGS_FILE
    _check_keys(raw, {"ntfy", "general"}, where)
    ntfy = raw.get("ntfy")
    if not isinstance(ntfy, dict):
        raise ConfigError(f"{where}：缺少 [ntfy] 这一段")
    w = f"{where} 的 [ntfy]"
    _check_keys(ntfy, {"server", "topic"}, w)
    server = _url(ntfy, "server", w) or "https://ntfy.sh"
    if ntfy.get("topic") == "":
        raise ConfigError(f"{w}：topic 还没填。填上手机 ntfy App 里订阅的那个 topic（它相当于密码，不放进 GitHub）")
    topic = _str(ntfy, "topic", w, required=True)
    assert topic is not None
    if not _TOPIC_RE.match(topic):
        raise ConfigError(f"{w}：topic 只能用英文字母、数字、- 和 _，最长 64 个字符")

    general = raw.get("general", {})
    if not isinstance(general, dict):
        raise ConfigError(f"{where}：[general] 这一段格式不对")
    w = f"{where} 的 [general]"
    _check_keys(general, {"notify_on_start", "late_grace_minutes", "user_agent", "daily_time"}, w)
    defaults = Settings(ntfy_server=server, ntfy_topic=topic)
    return Settings(
        ntfy_server=server,
        ntfy_topic=topic,
        notify_on_start=_bool(general, "notify_on_start", w, defaults.notify_on_start),
        late_grace_minutes=_int(general, "late_grace_minutes", w, defaults.late_grace_minutes, minimum=0),
        user_agent=_str(general, "user_agent", w, default=defaults.user_agent) or defaults.user_agent,
        daily_time=_clock(general, "daily_time", w, defaults.daily_time),
    )


# ---------- reminders.toml ----------

_REMINDER_KEYS = {
    "id", "title", "days", "dates", "times", "lead_minutes", "message", "url", "priority",
    "tags", "category", "start", "end", "exclude_dates", "deadline", "enabled",
}


def _parse_reminder(raw: Any, index: int) -> Reminder:
    where = f"{REMINDERS_FILE} 第 {index} 条提醒"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}：格式不对，每一条要用 [[reminder]] 开头")
    rid = _str(raw, "id", where, required=True)
    assert rid is not None
    where = f"{where}（id = {rid}）"
    _check_keys(raw, _REMINDER_KEYS, where)
    if not _ID_RE.match(rid):
        raise ConfigError(f"{where}：id 只能用英文字母、数字、- 和 _")

    days_raw, dates_raw = raw.get("days"), raw.get("dates")
    if (days_raw is None) == (dates_raw is None):
        raise ConfigError(f"{where}：days（每周哪几天）和 dates（具体日期）要写，而且只写其中一个")
    days: frozenset[int] | None = None
    dates: tuple[date, ...] | None = None
    if days_raw is not None:
        if days_raw == "daily":
            days = frozenset(range(7))
        elif isinstance(days_raw, list) and days_raw:
            picked = set()
            for d in days_raw:
                if not isinstance(d, str) or d.strip().lower() not in WEEKDAYS:
                    raise ConfigError(
                        f"{where}：days 里的「{d}」不认识，应该是 mon tue wed thu fri sat sun，或者写成 \"daily\""
                    )
                picked.add(WEEKDAYS[d.strip().lower()])
            days = frozenset(picked)
        else:
            raise ConfigError(f"{where}：days 应该像 [\"fri\"] 或 \"daily\"")
    else:
        if not isinstance(dates_raw, list) or not dates_raw:
            raise ConfigError(f"{where}：dates 应该是日期列表，例如 [2027-01-08]")
        dates = tuple(sorted({_date(d, where, "dates") for d in dates_raw}))

    times_raw = raw.get("times")
    if not isinstance(times_raw, list) or not times_raw:
        raise ConfigError(f"{where}：缺少 times，例如 times = [\"10:00\"]")
    times = tuple(sorted({_time(t, where) for t in times_raw}))

    lead_raw = raw.get("lead_minutes", [5])
    if isinstance(lead_raw, int) and not isinstance(lead_raw, bool):
        lead_raw = [lead_raw]
    if (
        not isinstance(lead_raw, list)
        or not lead_raw
        or any(isinstance(x, bool) or not isinstance(x, int) or not 0 <= x <= MAX_LEAD_MINUTES for x in lead_raw)
    ):
        raise ConfigError(f"{where}：lead_minutes 应该是 0 到 {MAX_LEAD_MINUTES} 之间的整数列表，例如 [60, 5]")

    exclude_raw = raw.get("exclude_dates", [])
    if not isinstance(exclude_raw, list):
        raise ConfigError(f"{where}：exclude_dates 应该是日期列表")

    start, end = _opt_date(raw, "start", where), _opt_date(raw, "end", where)
    if start and end and start > end:
        raise ConfigError(f"{where}：start 不能晚于 end")

    return Reminder(
        id=rid,
        title=_str(raw, "title", where, required=True) or "",
        times=times,
        days=days,
        dates=dates,
        lead_minutes=tuple(sorted(set(lead_raw), reverse=True)),
        message=_str(raw, "message", where, default="") or "",
        url=_url(raw, "url", where),
        priority=_choice(raw, "priority", where, "high", PRIORITIES),
        tags=_str_list(raw, "tags", where, ("performing_arts",)),
        category=_str(raw, "category", where, default="") or "",
        start=start,
        end=end,
        exclude_dates=frozenset(_date(d, where, "exclude_dates") for d in exclude_raw),
        deadline=_bool(raw, "deadline", where, False),
        enabled=_bool(raw, "enabled", where, True),
    )


# ---------- watchers.toml ----------

_WATCHER_KEYS = {
    "id", "name", "url", "interval_minutes", "contains", "not_contains", "css", "price_regex",
    "max_price", "notify_on_change", "message", "priority", "tags", "enabled",
}


def _parse_watcher(raw: Any, index: int) -> Watcher:
    where = f"{WATCHERS_FILE} 第 {index} 个监控"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}：格式不对，每一个要用 [[watcher]] 开头")
    wid = _str(raw, "id", where, required=True)
    assert wid is not None
    where = f"{where}（id = {wid}）"
    _check_keys(raw, _WATCHER_KEYS, where)
    if not _ID_RE.match(wid):
        raise ConfigError(f"{where}：id 只能用英文字母、数字、- 和 _")

    css = _str(raw, "css", where)
    if css:
        import soupsieve  # beautifulsoup4 自带

        try:
            soupsieve.compile(css)
        except Exception as e:  # soupsieve 的各种语法错误
            raise ConfigError(f"{where}：css「{css}」写得不对：{e}") from e

    max_price_raw = raw.get("max_price")
    max_price: float | None = None
    if max_price_raw is not None:
        if isinstance(max_price_raw, bool) or not isinstance(max_price_raw, (int, float)) or max_price_raw <= 0:
            raise ConfigError(f"{where}：max_price 应该是大于 0 的数字（英镑，不加引号），例如 25")
        max_price = float(max_price_raw)

    price_regex = _str(raw, "price_regex", where)
    if price_regex:
        try:
            re.compile(price_regex)
        except re.error as e:
            raise ConfigError(f"{where}：price_regex 写得不对：{e}") from e
    elif max_price is not None:
        price_regex = DEFAULT_PRICE_REGEX

    watcher = Watcher(
        id=wid,
        name=_str(raw, "name", where, required=True) or "",
        url=_url(raw, "url", where, required=True) or "",
        interval_minutes=_int(
            raw, "interval_minutes", where, 15, minimum=MIN_WATCH_INTERVAL,
            hint="（查得太勤会给网站添麻烦，也容易被封）",
        ),
        contains=_str(raw, "contains", where) or None,
        not_contains=_str(raw, "not_contains", where) or None,
        css=css or None,
        price_regex=price_regex or None,
        max_price=max_price,
        notify_on_change=_bool(raw, "notify_on_change", where, False),
        message=_str(raw, "message", where, default="") or "",
        priority=_choice(raw, "priority", where, "high", PRIORITIES),
        tags=_str_list(raw, "tags", where, ("ticket",)),
        enabled=_bool(raw, "enabled", where, True),
    )
    if not (watcher.contains or watcher.not_contains or watcher.max_price is not None or watcher.notify_on_change):
        raise ConfigError(
            f"{where}：没有设置任何条件。至少写一个：contains、not_contains、max_price 或 notify_on_change = true"
        )
    return watcher


# ---------- 总入口 ----------


def _parse_list(path: Path, table: str, parser: Callable[[Any, int], Any]) -> tuple[Any, ...]:
    if not path.exists():
        return ()
    raw = _read_toml(path)
    _check_keys(raw, {table}, path.name)
    items = raw.get(table, [])
    if not isinstance(items, list):
        raise ConfigError(f"{path.name}：每一条要用 [[{table}]] 开头")
    parsed = tuple(parser(item, i) for i, item in enumerate(items, 1))
    seen: set[str] = set()
    for item in parsed:
        if item.id in seen:
            raise ConfigError(f"{path.name}：id「{item.id}」重复了，每一条的 id 要不一样")
        seen.add(item.id)
    return parsed


def load_settings(config_dir: Path) -> Settings:
    """只读 settings.toml。另外两个配置文件写错了，也能拿到 ntfy 设置去推送报错。"""
    path = config_dir / SETTINGS_FILE
    if not path.exists() and (config_dir / SETTINGS_EXAMPLE).exists():
        raise ConfigError(
            "还没有 config/settings.toml（它存着 ntfy 的 topic，不放进 GitHub）。"
            "把 config/settings.example.toml 复制一份，改名为 settings.toml，再在 topic 那一行填上 topic。"
        )
    return _parse_settings(_read_toml(path))


def load_config(config_dir: Path) -> Config:
    settings = load_settings(config_dir)
    reminders = _parse_list(config_dir / REMINDERS_FILE, "reminder", _parse_reminder)
    watchers = _parse_list(config_dir / WATCHERS_FILE, "watcher", _parse_watcher)
    return Config(settings=settings, reminders=reminders, watchers=watchers)


def config_mtimes(config_dir: Path) -> dict[str, int | None]:
    """三个配置文件的修改时间，用来发现用户改了配置。"""
    out: dict[str, int | None] = {}
    for name in CONFIG_FILES:
        try:
            out[name] = (config_dir / name).stat().st_mtime_ns
        except FileNotFoundError:
            out[name] = None
    return out
