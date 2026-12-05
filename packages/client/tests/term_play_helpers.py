"""The play session driven by a scripted connection, for the client's play tests."""

import asyncio
from dataclasses import replace
from pathlib import Path

from client_fakes import FakeConnection, FakeServer, a_game, fake_services, scripted_factory
from taleweaver_client.config import Credentials
from taleweaver_client.term.io import TermIO
from taleweaver_client.term.play import PlaySession
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import (
    StatusLine,
)
from term_helpers import FakePrompt, FakeScreens, story_out

THEME = Theme(DARK, color=False)


STATUS = StatusLine(
    hero="Mira",
    level=1,
    hp=30,
    max_hp=40,
    mp=5,
    max_mp=10,
    coins=3,
    currency="gold",
    day=1,
    hour=9,
    place="Wendt",
)


class Table:
    def __init__(self, tmp_path: Path, attempts: list[object]) -> None:
        server = FakeServer()
        self.game = a_game()
        creds = Credentials(
            server_url="https://tw.example", username="mira", token=server.issue("mira").token
        )
        self.factory = scripted_factory(self.game, attempts)
        services = replace(fake_services(tmp_path, server, creds), connection_factory=self.factory)
        self.services = services
        self.prompt = FakePrompt()
        self.screens = FakeScreens()
        out, self.buffer = story_out()
        self.session = PlaySession(
            services,
            TermIO(None, None, out),
            THEME,
            prompt_factory=lambda io, theme: self.prompt,
            screen_factory=lambda io, theme: self.screens,
            backoff=[0.0],
            sleep=lambda s: asyncio.sleep(0),
        )
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self.session.run(self.game))

    def story(self) -> str:
        return self.buffer.getvalue()

    async def type(self, line: str | None) -> None:
        await self.prompt.lines.put(line)
        await asyncio.sleep(0.005)

    async def leave(self) -> None:
        await self.type("/quit")
        assert self.task is not None
        await asyncio.wait_for(self.task, 2)


def connected(*script: object) -> FakeConnection:
    return FakeConnection([*script, STATUS])
