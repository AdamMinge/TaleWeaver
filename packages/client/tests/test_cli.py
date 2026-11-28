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


def test_inline_needs_a_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["--inline"]) == 2
    assert "taleweaver needs a terminal to play" in capsys.readouterr().err


def test_inline_flags_choose_the_theme(monkeypatch: pytest.MonkeyPatch) -> None:
    from taleweaver_client.term.theme import LIGHT, Theme

    seen: list[Theme] = []
    monkeypatch.setattr(cli, "run_inline", lambda theme: seen.append(theme) or 0)
    assert main(["--inline", "--theme", "light", "--no-color"]) == 0
    assert seen[0].palette == LIGHT and not seen[0].color
