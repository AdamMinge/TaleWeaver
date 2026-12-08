"""What model calls cost, who pays, and the per-player spending limits."""

import logging
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.llm import (
    Billed,
    LLMClient,
    LLMError,
    LLMUsage,
    LookupTool,
    ModelCall,
    Prompt,
    Streamed,
    Structured,
    provider_named_by,
)
from taleweaver_server.domain.models import UsageRecord
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory

from .settings import LiveSettings, Price

log = logging.getLogger(__name__)

PER_MILLION = Decimal(1_000_000)
CENT_MICROS = Decimal("0.000001")


__all__ = ["PRICES", "Price"]  # Price is re-exported: it lives with the settings

# The default price table; the live one (with an admin's overrides) is in LiveSettings.
PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(Decimal("4"), Decimal("20"), Decimal("0.20"), Decimal("5.00")),
    "claude-sonnet-5-5": Price(Decimal("2"), Decimal("10"), Decimal("0.10"), Decimal("2.50")),
    "claude-haiku-5-5": Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.01"), Decimal("0.125")),
    # server-side fallback targets: a fallback-served reply bills at the fallback's rates
    "claude-opus-5": Price(Decimal("5"), Decimal("25"), Decimal("0.50"), Decimal("6.25")),
    "claude-opus-4-8": Price(Decimal("5"), Decimal("25"), Decimal("0.50"), Decimal("6.25")),
    "claude-sonnet-5": Price(Decimal("2"), Decimal("10"), Decimal("0.20"), Decimal("2.50")),
    # OpenAI (input up to 272K tokens; no premium for cache writes, so they cost as input)
    "gpt-6.2-astra": Price(Decimal("8"), Decimal("40"), Decimal("0.40"), Decimal("8")),
    "gpt-6-luna": Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.01"), Decimal("0.10")),
}
_warned: set[str] = set()


_SNAPSHOT = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8})$")  # gpt-6-luna-2026-09-30, claude-…-20261001


def _dearest(prices: Mapping[str, Price]) -> Price:
    return max(prices.values() or PRICES.values(), key=lambda p: (p.output, p.input))


def cost_of(usage: LLMUsage, model: str, prices: Mapping[str, Price]) -> Decimal:
    """What a call cost at `prices`. A model with no price is charged at the dearest known
    rate: limits fail safe, not free. A local model is free."""
    if provider_named_by(model) == "local":
        return Decimal(0)
    price = prices.get(model) or prices.get(_SNAPSHOT.sub("", model))
    if price is None:
        if model not in _warned:
            _warned.add(model)
            log.warning("no price for model %s: charging the dearest known rate", model)
        price = _dearest(prices)
    total = (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_tokens * price.cache_write
    ) / PER_MILLION
    return total.quantize(CENT_MICROS)


class SpendLimitError(DomainError):
    """The player has used up their play budget for now."""


def day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def month_start(now: datetime) -> datetime:
    return day_start(now).replace(day=1)


@dataclass(frozen=True)
class SpendReport:
    today: Decimal
    month: Decimal
    daily_limit: Decimal
    monthly_limit: Decimal


class CostReport:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock, live: LiveSettings) -> None:
        self._uow_factory, self._clock, self._live = uow_factory, clock, live

    async def execute(self, user_id: UUID) -> SpendReport:
        now = self._clock()
        async with self._uow_factory() as uow:
            user = await uow.users.get(user_id)
            today = await uow.usage.spent(user_id, day_start(now))
            month = await uow.usage.spent(user_id, month_start(now))
        settings = self._live.snapshot
        daily = (
            user.daily_limit_usd
            if user and user.daily_limit_usd is not None
            else settings.daily_limit
        )
        monthly = (
            user.monthly_limit_usd
            if user and user.monthly_limit_usd is not None
            else settings.monthly_limit
        )
        return SpendReport(today, month, daily, monthly)


class CheckSpend:
    """Run before any model call made for a player. It reads the spend before the call
    adds to it, so a player can overshoot by at most one in-flight turn per open game:
    accepted, since serialising a player's calls across games would cost more."""

    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock, live: LiveSettings) -> None:
        self._report = CostReport(uow_factory, clock, live)

    async def execute(self, user_id: UUID) -> None:
        r = await self._report.execute(user_id)
        if r.today >= r.daily_limit:
            raise SpendLimitError("You've reached today's play budget. It resets at 00:00 UTC.")
        if r.month >= r.monthly_limit:
            raise SpendLimitError(
                "You've reached this month's play budget. It resets on the 1st at 00:00 UTC."
            )


class MeteredLLM:
    """An LLMClient that records what every call was billed, by model, in its own unit of
    work: money spent stays recorded even when the call fails or the turn that spent it
    rolls back."""

    def __init__(  # noqa: PLR0913 - the client, where to record, and who pays
        self,
        inner: LLMClient,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        live: LiveSettings,
        *,
        user_id: UUID,
        game_id: UUID | None,
    ) -> None:
        self.provider = inner.provider
        self._inner, self._uow_factory, self._clock = inner, uow_factory, clock
        self._live = live
        self._user_id, self._game_id = user_id, game_id

    async def _record(self, call: ModelCall, billed: Billed) -> None:
        if not billed:
            return
        now, prices = self._clock(), self._live.snapshot.prices
        async with self._uow_factory() as uow:
            for entry in billed:
                record = UsageRecord(
                    id=uuid4(),
                    user_id=self._user_id,
                    game_id=self._game_id,
                    role=call.role,
                    provider=provider_named_by(entry.model) or self.provider,
                    model=entry.model,
                    usage=entry.usage,
                    cost_usd=cost_of(entry.usage, entry.model, prices),
                    created_at=now,
                )
                await uow.usage.add(record)
            await uow.commit()

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool[Any]] = (),
    ) -> Structured[T]:
        try:
            result = await self._inner.structured(call, prompt, schema, tools)
        except LLMError as e:
            await self._record(call, e.billed)
            raise
        await self._record(call, result.billed)
        return result

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        try:
            result = await self._inner.stream_text(call, prompt, on_text)
        except LLMError as e:
            await self._record(call, e.billed)
            raise
        await self._record(call, result.billed)
        return result
