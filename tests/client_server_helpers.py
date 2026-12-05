"""The real client against an in-process server, for the workspace's client tests."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI
from taleweaver_client.services import ClientServices
from taleweaver_client.term.play import PlaySession
from taleweaver_client.term.theme import DARK, Theme
from taleweaver_protocol import (
    GameSummary,
)
from term_helpers import ENTER


@asynccontextmanager
async def serving(app: FastAPI) -> AsyncIterator[str]:
    """The app on a free local port, in this event loop."""
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


PLAIN = Theme(DARK, color=False)


async def until(condition: Callable[[], bool], what: str, tries: int = 300) -> None:
    for _ in range(tries):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


class Inline:
    """The inline client's play session against a real server, driven by keys."""

    def __init__(self, io: Any, pipe: Any, story: Any, services: ClientServices) -> None:
        self.pipe, self.story_file = pipe, story
        self.session = PlaySession(services, io, PLAIN)
        self.task: asyncio.Task[None] | None = None

    def start(self, game: GameSummary, command: str = "") -> None:
        self.task = asyncio.create_task(self.session.run(game, command))

    def story(self) -> str:
        return str(self.story_file.getvalue())

    def screen(self) -> Any:
        return getattr(self.session, "_current", None)

    def prompting(self) -> bool:
        prompt = getattr(self.session, "_prompt", None)
        return prompt is not None and self.screen() is None and prompt._session.app.is_running

    async def type(self, line: str) -> None:
        await until(self.prompting, "the prompt")
        self.pipe.send_text(line + ENTER)
        await asyncio.sleep(0.05)

    async def press(self, keys: str) -> None:
        self.pipe.send_text(keys)
        await asyncio.sleep(0.15)

    async def leave(self) -> None:
        await self.type("/quit")
        assert self.task is not None
        await asyncio.wait_for(self.task, 5)
