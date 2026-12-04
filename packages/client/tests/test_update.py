"""`taleweaver update`: reinstall the client from the saved server's index, with uv."""

from pathlib import Path
from typing import Any

from taleweaver_client.config import Credentials, CredentialStore
from taleweaver_client.update import update


class Ran:
    def __init__(self, code: int = 0) -> None:
        self.code, self.calls = code, []  # type: ignore[var-annotated]

    def __call__(self, args: list[str], **kw: Any) -> Any:
        self.calls.append((args, kw))

        class Done:
            returncode = self.code

        return Done()


def store(tmp_path: Path, server: str | None = "https://tw.example") -> CredentialStore:
    s = CredentialStore(tmp_path / "credentials.json")
    if server:
        s.save(Credentials(server_url=server, username="mira", token="tok-secret"))
    return s


def test_update_runs_uv_with_the_saved_servers_index(tmp_path: Path) -> None:
    ran, said = Ran(), []
    code = update(
        store(tmp_path), run=ran, which=lambda n: "/usr/bin/uv", say=said.append, windows=False
    )
    assert code == 0
    ((args, kw),) = ran.calls
    assert args == [
        "/usr/bin/uv",
        "tool",
        "install",
        "--reinstall",
        "taleweaver",
        "--index",
        "https://tw.example/client/simple/",
    ]
    assert kw.get("shell") in (None, False) and kw.get("check") is False
    assert said[-1] == "TaleWeaver is up to date." and "tok-secret" not in " ".join(said)


def test_update_without_a_server_says_log_in_first(tmp_path: Path) -> None:
    ran, said = Ran(), []
    assert (
        update(store(tmp_path, None), run=ran, which=lambda n: "uv", say=said.append, windows=False)
        == 1
    )
    assert ran.calls == [] and said == ["Log in first: taleweaver login <server>."]


def test_update_without_uv_prints_the_command(tmp_path: Path) -> None:
    ran, said = Ran(), []
    assert (
        update(store(tmp_path), run=ran, which=lambda n: None, say=said.append, windows=False) == 1
    )
    assert ran.calls == []
    assert (
        said[-1]
        == "uv tool install --reinstall taleweaver --index https://tw.example/client/simple/"
    )


def test_update_reports_uvs_failure(tmp_path: Path) -> None:
    said: list[str] = []
    code = update(store(tmp_path), run=Ran(2), which=lambda n: "uv", say=said.append, windows=False)
    assert code == 2 and said[-1] == "The update didn't finish (uv exited with 2)."


def test_on_windows_update_prints_the_command_to_run_after_exiting(tmp_path: Path) -> None:
    ran, said = Ran(), []
    assert (
        update(store(tmp_path), run=ran, which=lambda n: "uv.exe", say=said.append, windows=True)
        == 0
    )
    assert ran.calls == []
    assert said[0] == "Windows can't replace a running program: close TaleWeaver, then run:"
    assert (
        said[1]
        == "uv tool install --reinstall taleweaver --index https://tw.example/client/simple/"
    )


def test_update_normalizes_the_saved_server(tmp_path: Path) -> None:
    ran: Ran = Ran()
    update(
        store(tmp_path, "https://tw.example/"),
        run=ran,
        which=lambda n: "uv",
        say=lambda t: None,
        windows=False,
    )
    ((args, _),) = ran.calls
    assert args[-1] == "https://tw.example/client/simple/"
