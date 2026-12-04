"""Stopping background tasks at shutdown: cancel, then wait for them to finish, so none
runs on against something already closed (the database engine, say)."""

import asyncio
import contextlib
from typing import Any


async def stop(task: asyncio.Task[Any] | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
