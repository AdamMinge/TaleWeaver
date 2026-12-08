"""The settings page: what the server runs with, and the admin's overrides of it.

Each save validates, stores, audits and refreshes the live settings at once. A value equal
to the default clears the override, so a later config change applies again."""

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.llm import LOCAL_PREFIX, local_name, provider_named_by
from taleweaver_server.domain.models import User
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory

from .admin import audit, check_limit, require_admin
from .settings import (
    LIMITS_KEY,
    MEMORY_KEY,
    MODELS_KEY,
    PRICES_KEY,
    Defaults,
    LiveSettings,
    Price,
    Snapshot,
    snapshot_of,
)

MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
WINDOW_RANGE = (2, 50)
IDLE_RANGE = (5, 1440)
PRICE_PLACES = Decimal("0.0001")
MAX_PRICE = Decimal("1000000")
SERVER = "server"  # the audit target of a settings change


@dataclass(frozen=True)
class PriceRow:
    model: str
    price: Price  # what it charges now
    default: Price | None  # the code's price; None: a model only the overrides know
    overridden: bool


@dataclass(frozen=True)
class SettingsPage:
    provider: str
    keys: Mapping[str, bool]  # provider -> set up (a key, or the local URL; never either)
    snapshot: Snapshot  # as stored now
    defaults: Defaults
    prices: list[PriceRow]


def check_model(model: str, providers: frozenset[str]) -> None:
    """A model id the server can call: its provider (if its name says one) is set up."""
    if not MODEL_ID.fullmatch(model):
        raise DomainError(f"{model[:40]!r} isn't a model id.")
    named = provider_named_by(model)
    if named == "local" and not local_name(model):
        raise DomainError(
            f"{LOCAL_PREFIX} names no model: write {LOCAL_PREFIX}<name>, "
            f"such as {LOCAL_PREFIX}qwen3:8b."
        )
    if named is None or named in providers:
        return
    if named == "local":
        raise DomainError(
            f"{model} is a {named} model, but no {named} model server is set up "
            "(TALEWEAVER_LOCAL_URL)."
        )
    raise DomainError(f"{model} is an {named} model, but this server has no {named} key.")


def price_of(texts: tuple[str, str, str, str]) -> Price:
    """A price from the form's four fields, in dollars per million tokens."""
    values = []
    for text in texts:
        try:
            value = Decimal(text.strip())
        except InvalidOperation:
            raise DomainError(f"{text.strip()[:20]!r} isn't an amount.") from None
        if not value.is_finite() or value < 0 or value >= MAX_PRICE:
            raise DomainError("Prices are dollars per million tokens: 0 or more, below 1,000,000.")
        if value != value.quantize(PRICE_PLACES):
            raise DomainError("A price can have at most four decimal places.")
        values.append(value)
    return Price(*values)


def _price_json(price: Price) -> dict[str, str]:
    return {name: str(value) for name, value in asdict(price).items()}


class _Save:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock, live: LiveSettings) -> None:
        self._uow_factory, self._clock, self._live = uow_factory, clock, live

    async def _store(
        self, admin: User, key: str, value: Any | None, action: str, detail: dict[str, Any]
    ) -> None:
        """Store `value` under `key` (None: clear it), audit, and refresh the live settings."""
        async with self._uow_factory() as uow:
            if value is None:
                await uow.settings.delete(key)
            else:
                await uow.settings.put(key, value, self._clock(), admin.id)
            await audit(uow, self._clock, admin, action, SERVER, detail)
            await uow.commit()
        await self._live.refresh()


class SettingsView:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        live: LiveSettings,
        provider: str,
        keys: Mapping[str, bool],
    ) -> None:
        self._uow_factory, self._live = uow_factory, live
        self._provider, self._keys = provider, dict(keys)

    async def execute(self, admin: User) -> SettingsPage:
        require_admin(admin)
        async with self._uow_factory() as uow:
            stored = await uow.settings.all()
        defaults = self._live.defaults
        snapshot = snapshot_of(defaults, stored)
        overrides = stored.get(PRICES_KEY)
        overridden = set(overrides) if isinstance(overrides, Mapping) else set()
        rows = [
            PriceRow(model, price, defaults.prices.get(model), model in overridden)
            for model, price in sorted(snapshot.prices.items())
        ]
        return SettingsPage(self._provider, self._keys, snapshot, defaults, rows)


class SaveModels(_Save):
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        live: LiveSettings,
        providers: frozenset[str],
    ) -> None:
        super().__init__(uow_factory, clock, live)
        self._providers = providers

    async def execute(self, admin: User, main: str, cheap: str) -> None:
        require_admin(admin)
        main, cheap = main.strip(), cheap.strip()
        if not main or not cheap:
            raise DomainError("Choose a main model and a cheap model.")
        for model in (main, cheap):
            check_model(model, self._providers)
        value = {"main": main, "cheap": cheap}
        same = (main, cheap) == self._live.defaults.models
        await self._store(admin, MODELS_KEY, None if same else value, "set_models", value)


class SavePrices(_Save):
    """One model's row: set it, or (`texts` None) remove the override."""

    async def execute(
        self, admin: User, model: str, texts: tuple[str, str, str, str] | None
    ) -> None:
        require_admin(admin)
        model = model.strip()
        if not MODEL_ID.fullmatch(model):
            raise DomainError(f"{model[:40]!r} isn't a model id.")
        async with self._uow_factory() as uow:
            stored = await uow.settings.all()
        current = stored.get(PRICES_KEY)
        overrides = dict(current) if isinstance(current, Mapping) else {}
        detail: dict[str, Any] = {"model": model}
        if texts is None:
            overrides.pop(model, None)
            detail["price"] = "default"
        else:
            price = price_of(texts)
            overrides[model] = detail["price"] = _price_json(price)
            if self._live.defaults.prices.get(model) == price:
                overrides.pop(model)  # the default again
        await self._store(admin, PRICES_KEY, overrides or None, "set_prices", detail)


class SaveDefaultLimits(_Save):
    async def execute(self, admin: User, daily: Decimal | None, monthly: Decimal | None) -> None:
        require_admin(admin)
        if daily is None or monthly is None:
            raise DomainError("Both default limits need an amount.")
        for limit in (daily, monthly):
            check_limit(limit)
        value = {"daily": str(daily), "monthly": str(monthly)}
        d = self._live.defaults
        same = (daily, monthly) == (d.daily_limit, d.monthly_limit)
        await self._store(admin, LIMITS_KEY, None if same else value, "set_limits_default", value)


class SaveMemory(_Save):
    async def execute(self, admin: User, window: int, idle_minutes: int) -> None:
        require_admin(admin)
        if not WINDOW_RANGE[0] <= window <= WINDOW_RANGE[1]:
            raise DomainError("The memory window is 2 to 50 turns.")
        if not IDLE_RANGE[0] <= idle_minutes <= IDLE_RANGE[1]:
            raise DomainError("Idle is 5 to 1440 minutes.")
        value = {"window": window, "idle_minutes": idle_minutes}
        d = self._live.defaults
        same = (window, idle_minutes) == (d.memory_window, d.idle_minutes)
        await self._store(admin, MEMORY_KEY, None if same else value, "set_memory", value)
