"""The end-to-end smoke test: the real stack (Postgres and the api image) with a replayed
GM, played through the real client. Slow (it builds the image) and needs Docker."""

import asyncio
import json
import os
import socket
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import yaml
from brain_builders import OPENING, foe, plan, start_combat
from client_server_helpers import PLAIN, Inline, until
from taleweaver_client.api import ApiClient
from taleweaver_client.config import CredentialStore
from taleweaver_client.connection import PlayConnection
from taleweaver_client.server_check import check_server
from taleweaver_client.services import ClientServices
from taleweaver_client.term.launcher import Launcher
from taleweaver_protocol import GameSummary
from term_helpers import ENTER, ScriptedUi, term

ROOT = Path(__file__).resolve().parent.parent
SMOKE = ROOT / "deploy" / "compose.smoke.yml"
ADMIN, PASSWORD = "smoke", "smoke-password-not-real"


def test_the_smoke_compose_never_reads_env() -> None:
    compose = yaml.safe_load(SMOKE.read_text())
    for name, service in compose["services"].items():
        assert "env_file" not in service, name
    assert compose["name"] == "taleweaver-smoke"
    (port,) = compose["services"]["api"]["ports"]
    assert port.startswith("127.0.0.1:")
    assert compose["services"]["api"]["environment"]["TALEWEAVER_LLM_PROVIDER"] == "replay"


def replies() -> list[object]:
    """The GM's replies, in the order the stack will ask for them."""
    opening_plan, opening_text = OPENING
    fight = plan(start_combat(foe("wolf")))
    return [
        opening_plan.model_dump(mode="json"),
        opening_text,
        fight.model_dump(mode="json"),
        "A wolf slinks out of the reeds.",
        "The fight is over; the reeds are quiet again.",
    ]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class Stack:
    """The smoke Compose stack on a free port, with the replies mounted."""

    def __init__(self, tmp_path: Path) -> None:
        script_dir = tmp_path / "smoke"
        script_dir.mkdir()
        (script_dir / "script.json").write_text(json.dumps(replies()))
        script_dir.chmod(0o755)
        (script_dir / "script.json").chmod(0o644)
        empty_env = tmp_path / "empty.env"
        empty_env.write_text("")  # Compose reads this, never the repo's .env
        self.port = free_port()
        inherited = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
        self.env = inherited | {"SMOKE_SCRIPT_DIR": str(script_dir), "SMOKE_PORT": str(self.port)}
        project = f"taleweaver-smoke-{uuid4().hex[:8]}"  # never the dev stack, nor another run
        self.compose = [
            "docker",
            "compose",
            "-p",
            project,
            "--env-file",
            str(empty_env),
            "-f",
            str(SMOKE),
        ]
        self.base = f"http://127.0.0.1:{self.port}"

    def run(self, *args: str, timeout: int = 900) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [*self.compose, *args],
            env=self.env,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    async def up(self) -> None:
        started = await asyncio.to_thread(self.run, "up", "-d", "--build")
        assert started.returncode == 0, started.stderr[-3000:]
        await self.wait_until_up()

    async def wait_until_up(self) -> None:
        for _ in range(180):
            if (await asyncio.to_thread(check_server, self.base)).ok:
                return
            await asyncio.sleep(1)
        logs = await asyncio.to_thread(self.run, "logs", "api", timeout=60)
        raise AssertionError("the api never came up:\n" + logs.stdout[-3000:])

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """Up on enter; down (volumes and image too) on exit, whatever happened. A failed
        teardown fails a passing test, but never hides a failing test's own error."""
        failed = True
        try:
            await self.up()
            yield
            failed = False
        finally:
            down = await asyncio.to_thread(
                self.run, "down", "-v", "--remove-orphans", "--rmi", "local", timeout=300
            )
            if down.returncode != 0 and failed:
                print("smoke teardown failed too:", down.stderr[-2000:], file=sys.stderr)
            elif down.returncode != 0:
                raise AssertionError(down.stderr[-2000:])


async def play_through(inline: Inline, game: GameSummary) -> None:
    """The opening, a turn that starts a fight, the fight to its end, the loot if won, and
    the aftermath."""
    slow = 1500  # tries of 20 ms: the replayed GM is quick, the containers less so
    inline.start(game)
    await until(lambda: OPENING[1] in inline.story(), "the opening", tries=slow)
    prompt = lambda: inline.session._prompt  # noqa: E731
    await until(lambda: inline.prompting() and prompt()._status is not None, "status")
    await inline.type("I walk on")
    await until(lambda: getattr(inline.screen(), "kind", "") == "fight", "the fight", tries=slow)
    fight = inline.screen()
    for _ in range(80):
        if fight.over:
            break
        await inline.press("1")
        await until(lambda: not fight.waiting or fight.over, "the next view", tries=slow)
    assert fight.over
    won = fight.view.outcome == "victory"
    await inline.press(ENTER)
    if won:
        await until(lambda: getattr(inline.screen(), "kind", "") == "loot", "the loot", tries=slow)
        await inline.press(ENTER)
    await until(lambda: "the reeds are quiet again" in inline.story(), "the aftermath", tries=slow)
    await inline.leave()


@pytest.mark.docker
@pytest.mark.slow
async def test_the_stack_plays_end_to_end(tmp_path: Path) -> None:
    stack = Stack(tmp_path)
    async with stack.running():
        async with httpx.AsyncClient() as http:
            index = (await http.get(f"{stack.base}/client/simple/taleweaver/")).text
        assert "taleweaver-" in index and ".whl#sha256=" in index
        services = ClientServices(
            store=CredentialStore(tmp_path / "credentials.json"),
            api_factory=ApiClient,
            connection_factory=PlayConnection.open,
            check_server=check_server,
        )
        with term(rows=40, columns=110) as (io, pipe, _, story):
            inline = Inline(io, pipe, story, services)
            played: list[GameSummary] = []

            async def play(game: GameSummary) -> None:
                played.append(game)
                await play_through(inline, game)

            ui = ScriptedUi(
                stack.base,
                ("enter", 0),
                ADMIN,
                PASSWORD,  # the server, then log in
                ("enter", 0),
                ("enter", 0),
                ("enter", 0),  # new game, the default pack, a class
                "Mira",
                "Smoke",
                "",
                "defaults",
            )
            await Launcher(services, ui, io.out, PLAIN, play).run()
        assert [g.title for g in played] == ["Smoke"]
        told = story.getvalue()
        assert "You arrive in Wendt." in told and "A wolf slinks out of the reeds." in told


def test_each_smoke_run_is_its_own_compose_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "taleweaver")  # e.g. the dev stack's
    monkeypatch.setenv("COMPOSE_FILE", "deploy/compose.yml")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first, second = Stack(tmp_path / "a"), Stack(tmp_path / "b")
    names = [s.compose[s.compose.index("-p") + 1] for s in (first, second)]
    assert names[0] != names[1] and all(n.startswith("taleweaver-smoke-") for n in names)
    assert not any(key.startswith("COMPOSE_") for key in first.env)


async def test_teardown_never_hides_the_real_failure(tmp_path: Path) -> None:
    stack = Stack(tmp_path)

    def run(*args: str, timeout: int = 900) -> subprocess.CompletedProcess[str]:
        failed = 1 if args[0] == "down" else 0
        return subprocess.CompletedProcess([*args], failed, "", "down failed")

    stack.run = run  # type: ignore[method-assign]
    stack.wait_until_up = lambda: asyncio.sleep(0)  # type: ignore[method-assign]
    with pytest.raises(ValueError, match="the real failure"):
        async with stack.running():
            raise ValueError("the real failure")
    with pytest.raises(AssertionError, match="down failed"):
        async with stack.running():
            pass
