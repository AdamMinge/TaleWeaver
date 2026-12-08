"""Server settings: the configured defaults, the overrides an admin saved, and the live
snapshot every process reads (refreshed every 30 seconds, and at once after a save)."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from typing import Any

from taleweaver_server.domain.llm import provider_named_by
from taleweaver_server.domain.models import Game
from taleweaver_server.domain.ports import UnitOfWorkFactory

log = logging.getLogger(__name__)

REFRESH_SECONDS = 30.0
PRICE_FIELDS = ("input", "output", "cache_read", "cache_write")
# The stored keys; a missing key means the default.
MODELS_KEY, PRICES_KEY, LIMITS_KEY, MEMORY_KEY, DEFAULT_PACK_KEY = (
    "models",
    "prices",
    "limits",
    "memory",
    "default_pack",
)


@dataclass(frozen=True)
class Price:
    """Dollars per million tokens."""

    input: Decimal
    output: Decimal
    cache_read: Decimal
    cache_write: Decimal


@dataclass(frozen=True)
class Defaults:
    """What the server runs with when nothing is overridden: from config and the code."""

    models: tuple[str, str]  # (main, cheap)
    prices: Mapping[str, Price]
    daily_limit: Decimal
    monthly_limit: Decimal
    memory_window: int
    idle_minutes: int


@dataclass(frozen=True)
class Snapshot:
    models: tuple[str, str]
    prices: Mapping[str, Price]
    daily_limit: Decimal
    monthly_limit: Decimal
    memory_window: int
    idle_minutes: int
    default_pack: str = ""  # "": none

    @classmethod
    def of(cls, defaults: Defaults) -> "Snapshot":
        return cls(
            models=defaults.models,
            prices=dict(defaults.prices),
            daily_limit=defaults.daily_limit,
            monthly_limit=defaults.monthly_limit,
            memory_window=defaults.memory_window,
            idle_minutes=defaults.idle_minutes,
        )


class BadSettingError(ValueError):
    """A stored value that can't be used; the default stands in for it."""


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise BadSettingError("not text")
    return value


def _int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BadSettingError("not a whole number")
    return value


def _decimal(value: Any) -> Decimal:
    if not isinstance(value, str | int) or isinstance(value, bool):
        raise BadSettingError("not a number")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise BadSettingError("not a number") from None
    if not number.is_finite() or number < 0:
        raise BadSettingError("not a non-negative number")
    return number


def _mapping(value: Any) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise BadSettingError("not an object")
    return value


def _models(value: Any, base: Snapshot) -> Snapshot:
    v = _mapping(value)
    main, cheap = _text(v.get("main", "")), _text(v.get("cheap", ""))
    return replace(base, models=(main or base.models[0], cheap or base.models[1]))


def _prices(value: Any, base: Snapshot) -> Snapshot:
    merged = dict(base.prices)  # the code's table stays the fallback
    for model, price in _mapping(value).items():
        p = _mapping(price)
        merged[model] = Price(*(_decimal(p[f]) for f in PRICE_FIELDS))
    return replace(base, prices=merged)


def _limits(value: Any, base: Snapshot) -> Snapshot:
    v = _mapping(value)
    daily, monthly = v.get("daily"), v.get("monthly")
    return replace(
        base,
        daily_limit=base.daily_limit if daily is None else _decimal(daily),
        monthly_limit=base.monthly_limit if monthly is None else _decimal(monthly),
    )


def _memory(value: Any, base: Snapshot) -> Snapshot:
    v = _mapping(value)
    return replace(
        base,
        memory_window=_int(v.get("window", base.memory_window)),
        idle_minutes=_int(v.get("idle_minutes", base.idle_minutes)),
    )


def _default_pack(value: Any, base: Snapshot) -> Snapshot:
    return replace(base, default_pack=_text(value))


_READERS: dict[str, Callable[[Any, Snapshot], Snapshot]] = {
    MODELS_KEY: _models,
    PRICES_KEY: _prices,
    LIMITS_KEY: _limits,
    MEMORY_KEY: _memory,
    DEFAULT_PACK_KEY: _default_pack,
}


def snapshot_of(defaults: Defaults, stored: Mapping[str, Any]) -> Snapshot:
    """The defaults with every usable override applied; an unusable one is logged and the
    default stands for that key alone."""
    snapshot = Snapshot.of(defaults)
    for key, read in _READERS.items():
        if key not in stored:
            continue
        try:
            snapshot = read(stored[key], snapshot)
        except (BadSettingError, KeyError, TypeError) as e:
            log.warning("the stored %s setting can't be used (%s): using the default", key, e)
    return snapshot


def default_pack_of(stored: Mapping[str, Any]) -> str:
    value = stored.get(DEFAULT_PACK_KEY, "")
    return value if isinstance(value, str) else ""


Sleep = Callable[[float], Awaitable[None]]


class LiveSettings:
    """The settings every consumer reads. `snapshot` never waits; `refresh` reads the
    database, keeping the last good snapshot when it can't."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        defaults: Defaults,
        provider: str = "",
        providers: frozenset[str] = frozenset(),
    ) -> None:
        self._uow_factory = uow_factory
        self.defaults = defaults
        # a game's models must belong to the server's provider or another one set up
        self._usable = (providers | {provider}) - {""}
        self._refreshing = asyncio.Lock()  # refreshes apply in the order they read
        self._snapshot = Snapshot.of(defaults)

    @property
    def snapshot(self) -> Snapshot:
        return self._snapshot

    def models_for(self, game: Game) -> tuple[str, str]:
        """The game's own models when an admin set them, else the server's."""
        options = game.options
        pair = (options.main_model, options.cheap_model)
        if not all(pair):
            return self._snapshot.models
        if self._usable and any(
            provider_named_by(m) not in (None, *self._usable) for m in pair
        ):  # set before a provider went away: they'd fail every call
            log.warning(
                "game %s: its models need a provider that isn't set up; using the server's",
                game.id,
            )
            return self._snapshot.models
        return pair

    async def refresh(self) -> None:
        async with self._refreshing:  # a slow periodic read can't undo a save's newer one
            try:
                async with self._uow_factory() as uow:
                    stored = await uow.settings.all()
                snapshot = snapshot_of(self.defaults, stored)
            except Exception:  # the database is away, say: the last good settings stand
                log.warning(
                    "settings refresh failed: keeping the last good settings", exc_info=True
                )
                return
            self._snapshot = snapshot

    async def run(self, every: float = REFRESH_SECONDS, sleep: Sleep = asyncio.sleep) -> None:
        """Refresh now and then every `every` seconds, until cancelled."""
        while True:
            await self.refresh()
            await sleep(every)
