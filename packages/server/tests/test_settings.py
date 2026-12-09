"""Server settings: the defaults from config, overrides from the database, and the live
snapshot every process reads."""

import asyncio
import logging
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from builders import T0, FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from settings_helpers import DEFAULTS, HAIKU
from taleweaver_server.application.metering import Price
from taleweaver_server.application.model_choices import ModelChoices
from taleweaver_server.application.settings import Defaults, LiveSettings, Snapshot
from taleweaver_server.application.settings_admin import (
    SaveDefaultLimits,
    SaveMemory,
    SaveModels,
    SavePrices,
    SettingsView,
)
from taleweaver_server.domain.errors import DomainError, ForbiddenError
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.ports import UnitOfWorkFactory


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


# --- the settings page's use cases --------------------------------------------------------


@dataclass
class Panel:
    factory: UnitOfWorkFactory
    clock: FakeClock
    admin: User
    live: LiveSettings

    async def audit(self) -> list[tuple[str, dict[str, Any]]]:
        async with self.factory() as uow:
            return [(e.action, e.detail) for e in await uow.audit.recent(50, 0)]

    async def stored(self) -> dict[str, Any]:
        async with self.factory() as uow:
            return await uow.settings.all()


async def panel() -> Panel:
    factory, clock = memory_uow_factory(MemoryStore()), FakeClock()
    admin = user("root", role=UserRole.ADMIN)
    async with factory() as uow:
        await uow.users.add(admin)
        await uow.commit()
    return Panel(factory, clock, admin, LiveSettings(factory, DEFAULTS))


async def test_save_models_validates_against_the_provider() -> None:
    p = await panel()
    save = SaveModels(
        p.factory, p.clock, p.live, ModelChoices(p.live, frozenset({"anthropic"}), None)
    )
    for main, cheap, sentence in [
        ("gpt-6.2-astra", "claude-haiku-5-5", "gpt-6.2-astra is an openai model"),
        ("", "claude-haiku-5-5", "Choose a main model and a cheap model."),
        ("claude opus", "claude-haiku-5-5", "isn't a model id"),
        ("claude-sonnet-5-5", "claude-haiku-5-5", "claude-sonnet-5-5 has no price on this server"),
    ]:
        with pytest.raises(DomainError, match=re.escape(sentence)):
            await save.execute(p.admin, main, cheap)
    await SavePrices(p.factory, p.clock, p.live).execute(
        p.admin, "claude-sonnet-5-5", ("2", "10", "0.1", "2.5")
    )  # a price makes it offered
    p.clock.advance(seconds=1)
    await save.execute(p.admin, " claude-sonnet-5-5 ", "claude-haiku-5-5")
    assert p.live.snapshot.models == ("claude-sonnet-5-5", "claude-haiku-5-5")  # refreshed
    p.clock.advance(seconds=1)
    await save.execute(p.admin, "claude-opus-5-5", "claude-haiku-5-5")  # the defaults again
    assert "models" not in await p.stored()  # cleared: config changes apply again


async def test_save_prices_adds_overrides_and_removes() -> None:
    p = await panel()
    save = SavePrices(p.factory, p.clock, p.live)
    sonnet = ("2", "10", "0.1", "2.5")
    await save.execute(p.admin, "claude-sonnet-5-5", sonnet)
    assert p.live.snapshot.prices["claude-sonnet-5-5"] == Price(
        Decimal("2"), Decimal("10"), Decimal("0.1"), Decimal("2.5")
    )
    await save.execute(p.admin, "claude-haiku-5-5", ("0.2", "1", "0.02", "0.25"))
    assert p.live.snapshot.prices["claude-haiku-5-5"].input == Decimal("0.2")
    for prices, sentence in [
        (("-1", "1", "0", "0"), "0 or more"),
        (("0.12345", "1", "0", "0"), "at most four decimal places"),
        (("x", "1", "0", "0"), "isn't an amount"),
    ]:
        with pytest.raises(DomainError, match=re.escape(sentence)):
            await save.execute(p.admin, "claude-haiku-5-5", prices)
    await save.execute(p.admin, "claude-haiku-5-5", None)  # remove the override
    assert p.live.snapshot.prices["claude-haiku-5-5"] == HAIKU  # the code's table again
    assert set((await p.stored())["prices"]) == {"claude-sonnet-5-5"}


async def test_save_limits_and_memory_ranges() -> None:
    p = await panel()
    limits = SaveDefaultLimits(p.factory, p.clock, p.live)
    await limits.execute(p.admin, Decimal("3.50"), Decimal("30"))
    assert (p.live.snapshot.daily_limit, p.live.snapshot.monthly_limit) == (
        Decimal("3.50"),
        Decimal("30"),
    )
    with pytest.raises(DomainError, match="can't be negative"):
        await limits.execute(p.admin, Decimal("-1"), Decimal("30"))
    with pytest.raises(DomainError, match="at most two decimals"):
        await limits.execute(p.admin, Decimal("1.234"), Decimal("30"))
    memory = SaveMemory(p.factory, p.clock, p.live)
    for window, idle, sentence in [
        (0, 20, "The memory window is 2 to 50 turns."),
        (51, 20, "The memory window is 2 to 50 turns."),
        (8, 4, "Idle is 5 to 1440 minutes."),
        (8, 1441, "Idle is 5 to 1440 minutes."),
    ]:
        with pytest.raises(DomainError, match=re.escape(sentence)):
            await memory.execute(p.admin, window, idle)
    await memory.execute(p.admin, 2, 1440)
    assert (p.live.snapshot.memory_window, p.live.snapshot.idle_minutes) == (2, 1440)


async def test_every_save_is_audited_without_keys() -> None:
    p = await panel()
    await SaveModels(
        p.factory, p.clock, p.live, ModelChoices(p.live, frozenset({"anthropic"}), None)
    ).execute(p.admin, "claude-haiku-5-5", "claude-opus-5-5")  # offered: priced, the default
    p.clock.advance(seconds=1)
    await SavePrices(p.factory, p.clock, p.live).execute(
        p.admin, "claude-sonnet-5-5", ("2", "10", "0.1", "2.5")
    )
    p.clock.advance(seconds=1)
    await SaveDefaultLimits(p.factory, p.clock, p.live).execute(
        p.admin, Decimal("3"), Decimal("30")
    )
    p.clock.advance(seconds=1)
    await SaveMemory(p.factory, p.clock, p.live).execute(p.admin, 10, 30)
    log = await p.audit()
    assert [a for a, _ in log] == ["set_memory", "set_limits_default", "set_prices", "set_models"]
    assert log[3][1] == {"main": "claude-haiku-5-5", "cheap": "claude-opus-5-5"}
    assert log[2][1]["model"] == "claude-sonnet-5-5" and log[2][1]["price"]["output"] == "10"
    assert log[1][1] == {"daily": "3", "monthly": "30"}
    assert log[0][1] == {"window": 10, "idle_minutes": 30}
    assert "key" not in repr(log).lower()


async def test_settings_view_shows_keys_only_as_set_and_marks_overrides() -> None:
    p = await panel()
    view = SettingsView(p.factory, p.live, "anthropic", {"anthropic": True, "openai": False})
    await SavePrices(p.factory, p.clock, p.live).execute(
        p.admin, "claude-haiku-5-5", ("0.2", "1", "0.02", "0.25")
    )
    page = await view.execute(p.admin)
    assert page.provider == "anthropic" and page.keys == {"anthropic": True, "openai": False}
    rows = {r.model: r for r in page.prices}
    assert rows["claude-haiku-5-5"].overridden and rows["claude-haiku-5-5"].default == HAIKU
    assert page.snapshot.memory_window == 8 and page.defaults == DEFAULTS
    with pytest.raises(ForbiddenError):
        await view.execute(user("mira"))


async def test_run_survives_an_unexpected_error(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import taleweaver_server.application.settings as settings_module

    factory = memory_uow_factory(MemoryStore())
    live = LiveSettings(factory, DEFAULTS)
    real = settings_module.snapshot_of
    calls = iter([AttributeError("surprise"), None, None])

    def flaky(defaults: Defaults, stored: Any) -> Snapshot:
        failure = next(calls)
        if failure is not None:
            raise failure
        return real(defaults, stored)

    monkeypatch.setattr(settings_module, "snapshot_of", flaky)
    sleeps: list[int] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(live.snapshot.memory_window)
        if len(sleeps) == 1:
            await put(factory, "memory", {"window": 11, "idle_minutes": 20})
        if len(sleeps) == 2:
            raise asyncio.CancelledError

    with caplog.at_level(logging.WARNING), pytest.raises(asyncio.CancelledError):
        await live.run(every=30, sleep=fake_sleep)
    assert sleeps == [8, 11]  # the loop went on after the failure
    assert "settings refresh failed" in caplog.text


def test_a_games_models_from_another_provider_are_ignored() -> None:
    from game_models_helpers import game_with
    from taleweaver_server.domain.models import GameOptions

    live = LiveSettings(memory_uow_factory(), DEFAULTS, provider="openai")
    stale = game_with(GameOptions(main_model="claude-sonnet-5-5", cheap_model="claude-opus-5"))
    assert live.models_for(stale) == DEFAULTS.models  # the server's, not a Claude id for OpenAI
    fitting = game_with(GameOptions(main_model="gpt-6.2-astra", cheap_model="gpt-6-luna"))
    assert live.models_for(fitting) == ("gpt-6.2-astra", "gpt-6-luna")
    unknown = game_with(GameOptions(main_model="my-local-model", cheap_model="my-local-small"))
    assert live.models_for(unknown) == ("my-local-model", "my-local-small")  # can't tell: kept


async def test_a_slow_refresh_cannot_undo_a_newer_one() -> None:
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    gate = asyncio.Event()
    old = {"models": {"main": "claude-sonnet-5-5", "cheap": ""}}
    new = {"models": {"main": "claude-opus-5", "cheap": ""}}
    reads: list[tuple[dict[str, Any], asyncio.Event | None]] = [(old, gate), (new, None)]

    @asynccontextmanager
    async def factory() -> Any:
        stored, wait = reads.pop(0)

        class Settings:
            async def all(self) -> dict[str, Any]:
                if wait is not None:
                    await wait.wait()  # a slow read of what was stored before the save
                return stored

        yield SimpleNamespace(settings=Settings())

    live = LiveSettings(factory, DEFAULTS)
    slow = asyncio.create_task(live.refresh())  # the periodic refresh, mid-read
    await asyncio.sleep(0)
    after_save = asyncio.create_task(live.refresh())  # a save's own refresh
    await asyncio.sleep(0)
    gate.set()
    await asyncio.gather(slow, after_save)
    assert live.snapshot.models[0] == "claude-opus-5"
