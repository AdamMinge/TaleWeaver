"""Driving an inline screen in tests: run it, press keys, read what it draws."""

import asyncio
from typing import Any


class Sent:
    def __init__(self) -> None:
        self.intents: list[Any] = []

    async def __call__(self, intent: Any) -> None:
        self.intents.append(intent)

    def __getitem__(self, i: int) -> Any:
        return self.intents[i]

    def __len__(self) -> int:
        return len(self.intents)


def drawn(screen: Any, rows: int = 30, columns: int = 100) -> str:
    return "".join(part for _, part, *_ in screen.render(rows, columns))


class Running:
    """`async with Running(screen, pipe) as press:` runs the screen; `await press(keys)`."""

    def __init__(self, screen: Any, pipe: Any) -> None:
        self.screen, self.pipe = screen, pipe
        self.task: asyncio.Task[Any] | None = None

    async def __aenter__(self) -> Any:
        self.task = asyncio.create_task(self.screen.run())
        await asyncio.sleep(0.02)

        async def press(keys: str) -> None:
            self.pipe.send_text(keys)
            await asyncio.sleep(0.15)

        return press

    async def __aexit__(self, *exc: object) -> None:
        assert self.task is not None
        self.screen.close()
        await asyncio.wait_for(self.task, 2)

    @property
    def closed(self) -> bool:
        return self.task is not None and self.task.done()
