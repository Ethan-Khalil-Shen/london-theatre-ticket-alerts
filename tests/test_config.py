import shutil
from datetime import date, time
from pathlib import Path

import pytest

from ticketbot.config import ConfigError, load_config
from ticketbot.paths import CONFIG_DIR


def write(config_dir: Path, name: str, text: str) -> None:
    (config_dir / name).write_text(text, encoding="utf-8")


def test_shipped_config_is_valid(tmp_path):
    """仓库里带的配置能用：settings.example.toml 填上 topic，加上 reminders.toml、watchers.toml。
    （真正的 settings.toml 不在仓库里，新电脑上刚下载时还没有。）"""
    for name in ("reminders.toml", "watchers.toml", "settings.example.toml"):
        shutil.copy(CONFIG_DIR / name, tmp_path / name)
    example = (tmp_path / "settings.example.toml").read_text(encoding="utf-8")
    assert 'topic = ""' in example  # 模板里不能带真的 topic
    write(tmp_path, "settings.toml", example.replace('topic = ""', 'topic = "test-topic"'))
    cfg = load_config(tmp_path)
    assert cfg.settings.ntfy_topic == "test-topic"
    assert cfg.reminders and cfg.watchers


def test_example_settings_needs_topic(tmp_path):
    shutil.copy(CONFIG_DIR / "settings.example.toml", tmp_path / "settings.toml")
    with pytest.raises(ConfigError, match="topic 还没填"):
        load_config(tmp_path)


def test_missing_settings_points_to_example(tmp_path):
    shutil.copy(CONFIG_DIR / "settings.example.toml", tmp_path / "settings.example.toml")
    with pytest.raises(ConfigError, match="settings.example.toml 复制一份"):
        load_config(tmp_path)


def test_reminder_parsing(config_dir):
    write(config_dir, "reminders.toml", """
[[reminder]]
id = "rush"
title = "Rush"
days = ["Mon", "fri"]
times = ["10:00", "9:30"]
lead_minutes = 5

[[reminder]]
id = "onsale"
title = "开票"
dates = [2027-01-08, "2027-01-09"]
times = ["10:00"]
lead_minutes = [10, 1440, 60]
exclude_dates = ["2027-01-09"]
""")
    rush, onsale = load_config(config_dir).reminders
    assert rush.days == frozenset({0, 4}) and rush.times == (time(9, 30), time(10, 0))
    assert rush.lead_minutes == (5,)
    assert onsale.dates == (date(2027, 1, 8), date(2027, 1, 9))
    assert onsale.lead_minutes == (1440, 60, 10)
    assert rush.deadline is False


def test_reminder_deadline_flag(config_dir):
    write(config_dir, "reminders.toml",
          '[[reminder]]\nid = "lottery"\ntitle = "抽签"\ndays = ["thu"]\ntimes = ["13:00"]\ndeadline = true\n')
    (r,) = load_config(config_dir).reminders
    assert r.deadline is True


def test_missing_files_mean_empty(config_dir):
    cfg = load_config(config_dir)
    assert cfg.reminders == () and cfg.watchers == ()


@pytest.mark.parametrize(("body", "expected"), [
    ('id = "a"\ntitle = "x"\ndays = "daily"\ntimes = ["10:00"]\nlead = 5', "不认识 lead"),
    ('id = "a"\ntitle = "x"\ndays = "daily"\ntimes = ["25:00"]', "不是时间"),
    ('id = "a"\ntitle = "x"\ndays = "daily"\ndates = [2027-01-01]\ntimes = ["10:00"]', "只写其中一个"),
    ('id = "a"\ntitle = "x"\ndays = ["fri", "someday"]\ntimes = ["10:00"]', "someday"),
    ('id = "a b"\ntitle = "x"\ndays = "daily"\ntimes = ["10:00"]', "id 只能用"),
    ('id = "a"\ntitle = "x"\ndays = "daily"\ntimes = ["10:00"]\nurl = "www.x.com"', "https://"),
    ('id = "a"\ntitle = "x"\ndays = "daily"\ntimes = ["10:00"]\ndeadline = "yes"', "true 或 false"),
])
def test_reminder_errors(config_dir, body, expected):
    write(config_dir, "reminders.toml", "[[reminder]]\n" + body + "\n")
    with pytest.raises(ConfigError, match=expected):
        load_config(config_dir)


def test_duplicate_ids(config_dir):
    one = '[[reminder]]\nid = "a"\ntitle = "x"\ndays = "daily"\ntimes = ["10:00"]\n'
    write(config_dir, "reminders.toml", one + one)
    with pytest.raises(ConfigError, match="重复"):
        load_config(config_dir)


@pytest.mark.parametrize(("body", "expected"), [
    ('id = "w"\nname = "x"\nurl = "https://e.com"', "没有设置任何条件"),
    ('id = "w"\nname = "x"\nurl = "https://e.com"\ncontains = "a"\ninterval_minutes = 1', "最小是 5"),
    ('id = "w"\nname = "x"\nurl = "https://e.com"\nmax_price = "25"', "max_price"),
    ('id = "w"\nname = "x"\nurl = "https://e.com"\ncontains = "a"\ncss = "div[["', "css"),
])
def test_watcher_errors(config_dir, body, expected):
    write(config_dir, "watchers.toml", "[[watcher]]\n" + body + "\n")
    with pytest.raises(ConfigError, match=expected):
        load_config(config_dir)


def test_max_price_gets_default_regex(config_dir):
    write(config_dir, "watchers.toml", '[[watcher]]\nid = "w"\nname = "x"\nurl = "https://e.com"\nmax_price = 25\n')
    (w,) = load_config(config_dir).watchers
    assert w.price_regex and w.max_price == 25.0


def test_daily_time_default_and_custom(config_dir):
    assert load_config(config_dir).settings.daily_time == time(22, 0)
    write(config_dir, "settings.toml", '[ntfy]\ntopic = "t"\n[general]\ndaily_time = "21:30"\n')
    assert load_config(config_dir).settings.daily_time == time(21, 30)


def test_daily_time_must_be_a_clock_time(config_dir):
    write(config_dir, "settings.toml", '[ntfy]\ntopic = "t"\n[general]\ndaily_time = "25:00"\n')
    with pytest.raises(ConfigError, match="daily_time"):
        load_config(config_dir)


def test_bad_topic(config_dir):
    write(config_dir, "settings.toml", '[ntfy]\ntopic = "有中文"\n')
    with pytest.raises(ConfigError, match="topic"):
        load_config(config_dir)


def test_toml_syntax_error_names_file(config_dir):
    write(config_dir, "watchers.toml", "[[watcher]\n")
    with pytest.raises(ConfigError, match="watchers.toml 格式有错"):
        load_config(config_dir)
