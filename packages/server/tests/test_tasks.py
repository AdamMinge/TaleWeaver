"""Background tasks stop cleanly: cancelled and awaited, so nothing runs on after
shutdown (a refresh against a disposed engine, say)."""

import asyncio

from api_helpers import memory_app
from taleweaver_server.entrypoints.tasks import stop


async def test_stop_waits_for_the_task_to_finish() -> None:
    cleaned: list[bool] = []

    async def forever() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)  # cleanup that itself awaits
            cleaned.append(True)

    task = asyncio.create_task(forever())
    await asyncio.sleep(0)
    await stop(task)
    assert cleaned == [True] and task.done()
    await stop(None)  # nothing to stop
    await stop(task)  # already finished


async def test_the_lifespan_stops_the_refresh_before_it_returns() -> None:
    m = memory_app()
    cleaned: list[bool] = []

    async def run() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleaned.append(True)

    m.services.live.run = run  # type: ignore[method-assign]
    async with m.app.router.lifespan_context(m.app):
        await asyncio.sleep(0)
    assert cleaned == [True]


async def test_stop_lets_the_callers_cancellation_through() -> None:
    import pytest

    async def slow_cleanup() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.05)

    inner = asyncio.create_task(slow_cleanup())
    await asyncio.sleep(0)
    outer = asyncio.create_task(stop(inner))
    await asyncio.sleep(0.01)
    outer.cancel()  # the one stopping is itself cancelled while it waits
    with pytest.raises(asyncio.CancelledError):
        await outer
