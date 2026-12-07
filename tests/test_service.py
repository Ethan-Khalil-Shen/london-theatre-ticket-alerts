import plistlib

import pytest

from ticketbot import service
from ticketbot.__main__ import build_parser


def test_daily_plist_checks_every_five_minutes_and_lets_program_decide(tmp_path):
    p = service.build_plist(root=tmp_path, python=tmp_path / ".venv/bin/python", error_log=tmp_path / "logs/e.log")
    assert p["Label"] == "local.ticketbot"
    assert p["ProgramArguments"] == [str(tmp_path / ".venv/bin/python"), "-m", "ticketbot", "daily", "--if-due"]
    assert p["WorkingDirectory"] == str(tmp_path)
    assert p["RunAtLoad"] is True  # 登录 Mac 时检查一次，错过的补跑
    assert p["StartCalendarInterval"] == [{"Minute": m} for m in (0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55)]
    assert "KeepAlive" not in p
    assert p["StandardErrorPath"] == str(tmp_path / "logs/e.log")


def test_always_plist_keeps_running(tmp_path):
    p = service.build_plist(service.MODE_ALWAYS, root=tmp_path, python=tmp_path / "py", error_log=tmp_path / "e.log")
    assert p["ProgramArguments"] == [str(tmp_path / "py"), "-m", "ticketbot", "run", "--keep-awake"]
    # 出错退出才重开；正常停止（暂停、关机）不重开
    assert p["KeepAlive"] == {"SuccessfulExit": False}
    assert "StartCalendarInterval" not in p


def test_installed_mode_reads_the_plist(tmp_path, monkeypatch):
    plist = tmp_path / "local.ticketbot.plist"
    monkeypatch.setattr(service, "PLIST_PATH", plist)
    assert service.installed_mode() is None
    plist.write_bytes(plistlib.dumps(service.build_plist(service.MODE_ALWAYS)))
    assert service.installed_mode() == service.MODE_ALWAYS
    plist.write_bytes(plistlib.dumps(service.build_plist(service.MODE_DAILY)))
    assert service.installed_mode() == service.MODE_DAILY
    plist.write_text("不是 plist", encoding="utf-8")
    assert service.installed_mode() == "unknown"


def test_plist_keeps_chinese_path(tmp_path):
    root = tmp_path / "伦敦音乐剧抢票助手"
    data = plistlib.dumps(service.build_plist(root=root, python=root / "py", error_log=root / "e.log"))
    assert plistlib.loads(data)["WorkingDirectory"] == str(root)


def test_parse_launchctl_print_takes_first_state():
    text = (
        "gui/501/local.ticketbot = {\n"
        "\tstate = running\n"
        "\tprogram = /x/python\n"
        "\truns = 2\n"
        "\tpid = 123\n"
        "\tlast exit code = 1\n"
        "\tendpoints = {\n"
        "\t\tstate = active\n"
        "\t}\n"
        "}\n"
    )
    assert service.parse_info(text) == {"state": "running", "runs": "2", "pid": "123", "last exit code": "1"}


def test_install_does_not_overwrite_a_different_file(tmp_path, monkeypatch):
    plist = tmp_path / "local.ticketbot.plist"
    plist.write_text("别人的内容", encoding="utf-8")
    python = tmp_path / "python"
    python.write_text("", encoding="utf-8")
    monkeypatch.setattr(service, "PLIST_PATH", plist)
    monkeypatch.setattr(service, "VENV_PYTHON", python)
    monkeypatch.setattr(service.sys, "platform", "darwin")
    monkeypatch.setattr(service, "_launchctl", lambda *a: pytest.fail("不应该调用 launchctl"))
    assert service.install() == 1
    assert plist.read_text(encoding="utf-8") == "别人的内容"


def test_uninstall_keeps_file_when_trash_fails(tmp_path, monkeypatch):
    plist = tmp_path / "local.ticketbot.plist"
    plist.write_text("x", encoding="utf-8")
    monkeypatch.setattr(service, "PLIST_PATH", plist)
    monkeypatch.setattr(service, "TRASH", str(tmp_path / "没有这个程序"))
    monkeypatch.setattr(service, "_info", lambda: None)
    assert service.uninstall() == 1
    assert plist.exists()


def test_install_refuses_to_replace_other_mode(tmp_path, monkeypatch):
    plist = tmp_path / "local.ticketbot.plist"
    plist.write_bytes(plistlib.dumps(service.build_plist(service.MODE_ALWAYS)))
    before = plist.read_bytes()
    python = tmp_path / "python"
    python.write_text("", encoding="utf-8")
    monkeypatch.setattr(service, "PLIST_PATH", plist)
    monkeypatch.setattr(service, "VENV_PYTHON", python)
    monkeypatch.setattr(service.sys, "platform", "darwin")
    monkeypatch.setattr(service, "_launchctl", lambda *a: pytest.fail("不应该调用 launchctl"))
    assert service.install() == 1  # 默认装每天定时的版本，但已经装了一直运行的
    assert plist.read_bytes() == before


def test_cli_run_and_service_arguments():
    parser = build_parser()
    assert parser.parse_args(["run", "--keep-awake"]).keep_awake is True
    assert parser.parse_args([]).cmd is None
    assert parser.parse_args(["daily", "--if-due"]).if_due is True
    assert parser.parse_args(["daily"]).if_due is False
    assert parser.parse_args(["service", "install", "--always"]).always is True
    assert parser.parse_args(["service", "status"]).action == "status"
    assert set(service.ACTIONS) == {"install", "status", "start", "stop", "restart", "uninstall"}
    with pytest.raises(SystemExit):
        parser.parse_args(["service", "explode"])
