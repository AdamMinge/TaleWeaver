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


def test_inline_needs_a_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main([]) == 2
    assert "taleweaver needs a terminal to play" in capsys.readouterr().err


def test_inline_flags_choose_the_theme(monkeypatch: pytest.MonkeyPatch) -> None:
    from taleweaver_client.term.theme import LIGHT, Theme

    seen: list[Theme] = []
    monkeypatch.setattr(cli, "run_client", lambda theme: seen.append(theme) or 0)
    assert main(["--theme", "light", "--no-color"]) == 0
    assert seen[0].palette == LIGHT and not seen[0].color


def test_ctrl_c_outside_a_prompt_exits_quietly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    from taleweaver_client.term import app
    from taleweaver_client.term.theme import DARK, Theme

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    def interrupted(coroutine: object) -> None:
        coroutine.close()  # type: ignore[attr-defined]
        raise KeyboardInterrupt

    monkeypatch.setattr(app.asyncio, "run", interrupted)
    assert app.run_client(Theme(DARK), services=object()) == 130  # type: ignore[arg-type]
    assert "Traceback" not in capsys.readouterr().err


def test_no_arguments_runs_the_launcher(monkeypatch: pytest.MonkeyPatch) -> None:
    from taleweaver_client.term.theme import DARK

    seen: list[object] = []
    monkeypatch.setattr(cli, "run_client", lambda theme: seen.append(theme) or 0)
    monkeypatch.setattr(cli, "saved_theme", lambda: None)
    assert main([]) == 0
    assert seen[0].palette == DARK  # type: ignore[attr-defined]


def test_inline_flag_is_gone() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--inline"])
    assert raised.value.code == 2


def test_saved_theme_is_used_and_the_flag_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    from taleweaver_client.term.theme import DARK, LIGHT

    seen: list[object] = []
    monkeypatch.setattr(cli, "run_client", lambda theme: seen.append(theme) or 0)
    monkeypatch.setattr(cli, "saved_theme", lambda: "light")
    main([])
    main(["--theme", "dark"])
    assert [t.palette for t in seen] == [LIGHT, DARK]  # type: ignore[attr-defined]


def test_login_needs_a_terminal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import sys

    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["login"]) == 2
    assert "needs a terminal" in capsys.readouterr().err


def test_login_passes_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []
    monkeypatch.setattr(cli, "run_login", lambda theme, server: seen.append(server) or 0)
    assert main(["login", "tw.example"]) == 0 and main(["login"]) == 0
    assert seen == ["tw.example", None]


def test_logout_forgets_the_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: object
) -> None:
    from pathlib import Path

    from taleweaver_client.config import Credentials, CredentialStore

    store = CredentialStore(Path(str(tmp_path)) / "credentials.json")
    store.save(Credentials(server_url="https://tw.example", username="mira", token="tok-secret"))
    monkeypatch.setattr(cli, "default_store", lambda: store)
    monkeypatch.setattr(cli, "revoke", lambda creds: None)  # the server isn't asked in a test
    assert main(["logout"]) == 0
    assert store.load().token is None  # type: ignore[union-attr]
    out = capsys.readouterr().out
    assert "Logged out." in out and "tok-secret" not in out


def test_logout_forgets_first_even_if_the_server_hangs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: object
) -> None:
    from pathlib import Path

    from taleweaver_client.config import Credentials, CredentialStore

    store = CredentialStore(Path(str(tmp_path)) / "credentials.json")
    store.save(Credentials(server_url="https://tw.example", username="mira", token="tok-secret"))
    monkeypatch.setattr(cli, "default_store", lambda: store)

    def interrupted(creds: object) -> None:
        assert store.load().token is None  # type: ignore[union-attr]  # forgotten before asking
        raise KeyboardInterrupt  # the player gave up waiting on the server

    monkeypatch.setattr(cli, "revoke", interrupted)
    assert main(["logout"]) == 0
    assert "Logged out." in capsys.readouterr().out


def test_update_is_a_subcommand(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bool] = []
    monkeypatch.setattr(cli, "run_update", lambda: seen.append(True) or 0)
    assert main(["update"]) == 0 and seen == [True]


def test_sandbox_subcommand_runs_test_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []
    monkeypatch.setattr(cli, "run_sandbox", lambda theme: seen.append(theme) or 3)
    assert main(["sandbox"]) == 3 and len(seen) == 1
