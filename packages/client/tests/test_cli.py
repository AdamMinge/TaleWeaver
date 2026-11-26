import pytest
from taleweaver_client import cli, server_check
from taleweaver_client.cli import main
from taleweaver_protocol import PROTOCOL_VERSION


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"taleweaver 0.1.0 (protocol {PROTOCOL_VERSION})"


def test_ping_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "check_server", lambda url: server_check.ServerCheck(False, "nope"))
    assert main(["ping", "x"]) == 1
    assert "nope" in capsys.readouterr().out


def test_no_arguments_runs_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[bool] = []
    monkeypatch.setattr(cli, "run_app", lambda: ran.append(True))
    assert main([]) == 0
    assert ran == [True]
