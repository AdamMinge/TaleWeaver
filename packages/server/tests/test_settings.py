"""Server settings: the defaults from config, overrides from the database, and the live
snapshot every process reads."""

import asyncio
import logging
from decimal import Decimal
from typing import Any

import pytest
from builders import T0
from fakes import MemoryStore, memory_uow_factory
from taleweaver_server.application.metering import Price
from taleweaver_server.application.settings import Defaults, LiveSettings, Snapshot
from taleweaver_server.domain.ports import UnitOfWorkFactory

HAIKU = Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.01"), Decimal("0.125"))
DEFAULTS = Defaults(
    models=("claude-opus-5-5", "claude-haiku-5-5"),
    prices={"claude-haiku-5-5": HAIKU},
    daily_limit=Decimal("2.00"),
    monthly_limit=Decimal("20.00"),
    memory_window=8,
    idle_minutes=20,
)


async def put(factory: UnitOfWorkFactory, key: str, value: Any) -> None:
    async with factory() as uow:
        await uow.settings.put(key, value, T0, None)
        await uow.commit()


async def test_snapshot_is_the_defaults_until_overridden() -> None:
    live = LiveSettings(memory_uow_factory(), DEFAULTS)
    assert live.snapshot == Snapshot(
        models=("claude-opus-5-5", "claude-haiku-5-5"),
        prices={"claude-haiku-5-5": HAIKU},
        daily_limit=Decimal("2.00"),
        monthly_limit=Decimal("20.00"),
        memory_window=8,
        idle_minutes=20,
        default_pack="",
    )
    await live.refresh()  # nothing stored: still the defaults
    assert live.snapshot == Snapshot.of(DEFAULTS)


async def test_refresh_merges_overrides_and_keeps_the_last_good_on_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    factory = memory_uow_factory(MemoryStore())
    live = LiveSettings(factory, DEFAULTS)
    await put(factory, "models", {"main": "claude-sonnet-5-5", "cheap": ""})
    await put(
        factory,
        "prices",
        {
            "claude-sonnet-5-5": {
                "input": "2",
                "output": "10",
                "cache_read": "0.1",
                "cache_write": "2.5",
            }
        },
    )
    await put(factory, "limits", {"daily": "3.50", "monthly": None})
    await put(factory, "memory", {"window": 12, "idle_minutes": 45})
    await put(factory, "default_pack", "sea")
    await live.refresh()
    s = live.snapshot
    assert s.models == ("claude-sonnet-5-5", "claude-haiku-5-5")  # "" keeps the default
    assert s.prices["claude-haiku-5-5"] == HAIKU  # the code's table stays the fallback
    assert s.prices["claude-sonnet-5-5"] == Price(
        Decimal("2"), Decimal("10"), Decimal("0.1"), Decimal("2.5")
    )
    assert (s.daily_limit, s.monthly_limit) == (Decimal("3.50"), Decimal("20.00"))
    assert (s.memory_window, s.idle_minutes, s.default_pack) == (12, 45, "sea")

    def broken() -> Any:
        raise ConnectionError("database down")

    failing = LiveSettings(broken, DEFAULTS)
    failing._snapshot = s  # as if it had refreshed before
    with caplog.at_level(logging.WARNING):
        await failing.refresh()
    assert failing.snapshot is s
    assert "settings refresh failed" in caplog.text


async def test_a_bad_stored_value_falls_back_for_that_key_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    factory = memory_uow_factory(MemoryStore())
    await put(factory, "memory", {"window": "lots"})
    await put(factory, "default_pack", "sea")
    live = LiveSettings(factory, DEFAULTS)
    with caplog.at_level(logging.WARNING):
        await live.refresh()
    assert (live.snapshot.memory_window, live.snapshot.default_pack) == (8, "sea")
    assert "memory" in caplog.text


async def test_run_refreshes_on_its_period() -> None:
    factory = memory_uow_factory(MemoryStore())
    live = LiveSettings(factory, DEFAULTS)
    seen: list[tuple[float, int]] = []
    windows = iter([12, 13])

    async def fake_sleep(seconds: float) -> None:
        seen.append((seconds, live.snapshot.memory_window))
        try:
            await put(factory, "memory", {"window": next(windows), "idle_minutes": 20})
        except StopIteration:
            raise asyncio.CancelledError from None

    with pytest.raises(asyncio.CancelledError):
        await live.run(every=30, sleep=fake_sleep)
    assert seen == [(30, 8), (30, 12), (30, 13)]
