"""The end-to-end smoke test: the real stack (Postgres and the api image) with a replayed
GM. It checks the image serves the web client, then plays as the browser does (a session
cookie, the web header, the socket with its Origin): log in, a new game, the opening, a
turn that starts a fight, the fight to its end and the aftermath. Slow (it builds the image) and needs Docker."""

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
import yaml
from brain_builders import OPENING, foe, plan, start_combat
from taleweaver_protocol import PROTOCOL_VERSION
from websockets.asyncio.client import ClientConnection, connect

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
        async with httpx.AsyncClient(base_url=self.base, timeout=5) as http:
            for _ in range(180):
                try:
                    if (await http.get("/api/v1/health")).status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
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


Message = dict[str, Any]


class Player:
    """The play socket as the browser drives it: every story line kept, messages awaited."""

    def __init__(self, ws: ClientConnection) -> None:
        self.ws = ws
        self.story: list[str] = []

    async def send(self, message: Message) -> None:
        await self.ws.send(json.dumps(message))

    async def until(self, wanted: Callable[[Message], bool], what: str) -> Message:
        while True:
            try:
                raw = await asyncio.wait_for(self.ws.recv(), timeout=60)
            except TimeoutError:
                raise AssertionError(f"no {what}; the story so far: {self.story[-5:]}") from None
            message: Message = json.loads(raw)
            if message["type"] == "story":
                self.story.append(message["text"])
            elif message["type"] == "error":
                raise AssertionError(f"the server refused while waiting for {what}: {message}")
            if wanted(message):
                return message

    def told(self, text: str) -> bool:
        return any(text in line for line in self.story)


def fight_view(message: Message) -> bool:
    return message["type"] == "screen" and message["screen"] == "fight"


async def play_through(player: Player) -> None:
    """The opening, a turn that starts a fight, meeting it head on, the fight to its end,
    and the aftermath."""
    await player.send({"type": "hello", "protocol_version": PROTOCOL_VERSION})
    await player.until(lambda m: m["type"] == "turn_done", "end of the opening")
    assert player.told("You arrive in Wendt.")
    await player.send({"type": "action", "text": "I walk on"})
    view = (await player.until(fight_view, "fight"))["view"]
    for _ in range(80):
        if view["outcome"]:
            break
        group = "approach" if view["approach"] else "actions"  # the preview first: fight
        choice = next(c for c in view["choices"] if c["group"] == group)
        await player.send(
            {"type": "intent", "screen": "fight", "choice": choice["index"], "step": view["step"]}
        )
        view = (await player.until(fight_view, "the next fight view"))["view"]
    assert view["outcome"], "the fight never ended"
    await player.until(
        lambda m: m["type"] == "story" and "the reeds are quiet again" in m["text"], "aftermath"
    )


WEB = {"X-TaleWeaver": "web"}  # what the browser's fetches send with the session cookie


async def new_game(http: httpx.AsyncClient) -> str:
    """Log in as the browser does (a session cookie), start a game on the default pack."""
    login = await http.post(
        "/api/v1/auth/session", json={"username": ADMIN, "password": PASSWORD}, headers=WEB
    )
    assert login.status_code == 200, login.text
    assert http.cookies, "no session cookie"
    refused = await http.get("/api/v1/games")  # the cookie alone, without the web header
    assert refused.status_code == 401, refused.text
    packs = (await http.get("/api/v1/packs", headers=WEB)).json()
    pack = next((p for p in packs if p["default"]), packs[0])
    archetypes = (await http.get(f"/api/v1/packs/{pack['pack_id']}/archetypes", headers=WEB)).json()
    created = await http.post(
        "/api/v1/games",
        headers=WEB,
        json={
            "pack_id": pack["pack_id"],
            "archetype_id": archetypes[0]["id"],
            "hero_name": "Mira",
            "title": "Smoke",
        },
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def check_the_web_client(http: httpx.AsyncClient) -> None:
    """/ is the built app with its headers; its script is served and cached for good."""
    page = await http.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert '<div id="root">' in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    script = re.search(r'src="(/assets/[^"]+\.js)"', page.text)
    assert script, page.text[:500]
    asset = await http.get(script.group(1))
    assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]


@pytest.mark.docker
@pytest.mark.slow
async def test_the_stack_serves_the_web_client_and_plays_end_to_end(tmp_path: Path) -> None:
    stack = Stack(tmp_path)
    async with stack.running():
        async with httpx.AsyncClient(base_url=stack.base, timeout=30) as http:
            await check_the_web_client(http)
            game_id = await new_game(http)
            cookie = "; ".join(f"{name}={value}" for name, value in http.cookies.items())
        url = stack.base.replace("http", "ws", 1) + f"/api/v1/games/{game_id}/play"
        # the browser's socket: the session cookie and its own page as the Origin
        async with connect(url, origin=stack.base, additional_headers={"Cookie": cookie}) as ws:
            player = Player(ws)
            await play_through(player)
        assert player.told("You arrive in Wendt.") and player.told(
            "A wolf slinks out of the reeds."
        )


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
