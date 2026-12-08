from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from builders import FakeClock, fixed_live, game, state, user, version
from fakes import MemoryStore, memory_uow_factory
from llm_fakes import ScriptedLLM
from pydantic import BaseModel
from taleweaver_server.application.metering import (
    PRICES,
    CheckSpend,
    CostReport,
    MeteredLLM,
    SpendLimitError,
    cost_of,
)
from taleweaver_server.application.views import cost_panel
from taleweaver_server.domain.llm import (
    ChatMessage,
    LLMCutOffError,
    LLMUnavailableError,
    LLMUsage,
    ModelCall,
    ModelUsage,
    Prompt,
    SystemBlock,
)
from taleweaver_server.domain.models import UsageRecord

NOW = datetime(2026, 11, 26, 15, tzinfo=UTC)
CALL = ModelCall(role="decide", model="claude-opus-5-5", effort="medium", max_tokens=100)
PROMPT = Prompt(system=(SystemBlock("rules"),), messages=(ChatMessage("user", "hi"),))
LIVE = fixed_live()


def test_cost_of_known_models_and_cache_tokens() -> None:
    assert cost_of(LLMUsage(1_000_000, 0), "claude-opus-5-5", PRICES) == Decimal("4.000000")
    assert cost_of(LLMUsage(0, 1_000_000), "claude-opus-5-5", PRICES) == Decimal("20.000000")
    mixed = LLMUsage(
        input_tokens=1000, output_tokens=500, cache_read_tokens=10_000, cache_write_tokens=2000
    )
    assert cost_of(mixed, "claude-haiku-5-5", PRICES) == Decimal(
        "0.000700"
    )  # 0.0001+0.00025+0.0001+0.00025


@pytest.mark.parametrize("model", ["claude-opus-5", "claude-opus-4-8"])
def test_fallback_models_have_prices(model: str) -> None:
    assert cost_of(LLMUsage(1_000_000, 1_000_000), model, PRICES) == Decimal(
        "30.000000"
    )  # $5 + $25


def test_unknown_model_is_priced_at_the_dearest_known_rate() -> None:
    dearest = max(cost_of(LLMUsage(1000, 1000), m, PRICES) for m in PRICES)
    assert cost_of(LLMUsage(1000, 1000), "mystery-model", PRICES) == dearest > 0


def record(user_id, cost: str, at: datetime, game_id=None) -> UsageRecord:  # type: ignore[no-untyped-def]
    return UsageRecord(
        id=uuid4(),
        user_id=user_id,
        game_id=game_id,
        role="decide",
        provider="anthropic",
        model="claude-opus-5-5",
        usage=LLMUsage(1, 1),
        cost_usd=Decimal(cost),
        created_at=at,
    )


class Answer(BaseModel):
    ok: bool


async def test_metered_llm_records_usage_even_if_the_turn_rolls_back() -> None:
    store = MemoryStore()
    factory = memory_uow_factory(store)
    mira = user()
    async with factory() as uow:
        await uow.users.add(mira)
        await uow.commit()
    llm = MeteredLLM(
        ScriptedLLM([Answer(ok=True)], model="claude-opus-5-5"),
        factory,
        FakeClock(NOW),
        LIVE,
        user_id=mira.id,
        game_id=None,
    )
    with pytest.raises(RuntimeError):
        async with factory():  # the turn's own unit of work
            await llm.structured(CALL, PROMPT, Answer)
            raise RuntimeError("the turn failed after paying")
    (row,) = store.data.usage.values()
    assert (row.role, row.model, row.usage) == ("decide", "claude-opus-5-5", LLMUsage(1000, 200))
    assert row.cost_usd == Decimal("0.008000")


async def test_failed_calls_record_what_they_billed() -> None:
    store = MemoryStore()
    factory = memory_uow_factory(store)
    cut = LLMCutOffError()
    cut.billed = (ModelUsage("claude-opus-5-5", LLMUsage(0, 1_000_000)),)
    llm = MeteredLLM(
        ScriptedLLM([cut, LLMUnavailableError()]),
        factory,
        FakeClock(NOW),
        LIVE,
        user_id=uuid4(),
        game_id=None,
    )
    with pytest.raises(LLMCutOffError):
        await llm.structured(CALL, PROMPT, Answer)
    with pytest.raises(LLMUnavailableError):  # nothing billed: nothing recorded
        await llm.stream_text(CALL, PROMPT, _ignore)
    (row,) = store.data.usage.values()
    assert (row.model, row.cost_usd) == ("claude-opus-5-5", Decimal("20.000000"))


async def _ignore(text: str) -> None:
    return None


async def test_each_model_in_a_call_is_priced_at_its_own_rate() -> None:
    store = MemoryStore()
    factory = memory_uow_factory(store)
    billed = (
        ModelUsage("claude-opus-5-5", LLMUsage(1_000_000, 0)),
        ModelUsage("claude-opus-5", LLMUsage(1_000_000, 0)),
    )
    llm = MeteredLLM(
        ScriptedLLM(["Rain."], billed=billed),
        factory,
        FakeClock(NOW),
        LIVE,
        user_id=uuid4(),
        game_id=None,
    )
    await llm.stream_text(CALL, PROMPT, _ignore)
    rows = sorted((r.model, r.cost_usd) for r in store.data.usage.values())
    assert rows == [
        ("claude-opus-5", Decimal("5.000000")),
        ("claude-opus-5-5", Decimal("4.000000")),
    ]


async def test_check_spend_daily_then_monthly_with_user_override_and_reset_messages() -> None:
    store = MemoryStore()
    factory = memory_uow_factory(store)
    mira, bob = user("mira"), user("bob", daily_limit_usd=Decimal("5.00"))
    async with factory() as uow:
        await uow.users.add(mira)
        await uow.users.add(bob)
        await uow.usage.add(record(mira.id, "1.99", NOW))
        await uow.usage.add(record(bob.id, "2.50", NOW))
        await uow.commit()
    check = CheckSpend(factory, FakeClock(NOW), LIVE)
    await check.execute(mira.id)
    await check.execute(bob.id)  # his own limit is higher
    async with factory() as uow:
        await uow.usage.add(record(mira.id, "0.01", NOW))
        await uow.usage.add(record(bob.id, "18.00", datetime(2026, 11, 2, tzinfo=UTC)))
        await uow.commit()
    with pytest.raises(SpendLimitError, match=r"today's play budget\. It resets at 00:00 UTC"):
        await check.execute(mira.id)
    with pytest.raises(SpendLimitError, match="this month's play budget"):
        await check.execute(bob.id)
    tomorrow = CheckSpend(factory, FakeClock(datetime(2026, 11, 27, 0, 1, tzinfo=UTC)), LIVE)
    await tomorrow.execute(mira.id)


async def test_cost_report_and_panel() -> None:
    store = MemoryStore()
    factory = memory_uow_factory(store)
    mira = user()
    async with factory() as uow:
        await uow.users.add(mira)
        await uow.usage.add(record(mira.id, "0.42", NOW))
        await uow.usage.add(record(mira.id, "2.68", datetime(2026, 11, 3, tzinfo=UTC)))
        await uow.usage.add(record(mira.id, "9.00", datetime(2026, 10, 30, tzinfo=UTC)))
        await uow.commit()
    report = await CostReport(factory, FakeClock(NOW), LIVE).execute(mira.id)
    assert cost_panel(report).rows == [
        ("Today", "$0.42 of $2.00"),
        ("This month", "$3.10 of $20.00"),
    ]


__all__ = ["game", "state", "version"]


def test_openai_prices() -> None:
    assert cost_of(LLMUsage(0, 1_000_000), "gpt-6.2-astra", PRICES) == Decimal("40.000000")
    cached = LLMUsage(input_tokens=0, output_tokens=0, cache_read_tokens=600_000)
    assert cost_of(cached, "gpt-6-luna", PRICES) == Decimal("0.006000")


@pytest.mark.parametrize(
    "model", ["gpt-6-luna-2026-09-30", "claude-haiku-5-5-20261001", "gpt-6-luna"]
)
def test_dated_snapshots_are_priced_as_their_model(model: str) -> None:
    assert cost_of(LLMUsage(1_000_000, 0), model, PRICES) == Decimal(
        "0.100000"
    )  # Luna and Haiku: $0.10


async def test_metered_calls_charge_the_live_price_table() -> None:
    from builders import T0, fixed_live

    store = MemoryStore()
    factory = memory_uow_factory(store)
    mira = user()
    async with factory() as uow:
        await uow.users.add(mira)
        await uow.commit()
    live = fixed_live(factory)
    llm = MeteredLLM(
        ScriptedLLM([Answer(ok=True), Answer(ok=True)], model="claude-opus-5-5"),
        factory,
        FakeClock(NOW),
        live,
        user_id=mira.id,
        game_id=None,
    )
    await llm.structured(CALL, PROMPT, Answer)
    async with factory() as uow:
        doubled = {"input": "8", "output": "40", "cache_read": "0.4", "cache_write": "10"}
        await uow.settings.put("prices", {"claude-opus-5-5": doubled}, T0, None)
        await uow.commit()
    await live.refresh()
    await llm.structured(CALL, PROMPT, Answer)
    costs = sorted(r.cost_usd for r in store.data.usage.values())
    assert costs == [Decimal("0.008000"), Decimal("0.016000")]


def test_local_models_are_free_and_unknown_ones_still_dear() -> None:
    from taleweaver_server.application.metering import PRICES, cost_of

    usage = LLMUsage(1_000_000, 1_000_000)
    assert cost_of(usage, "local/qwen3:8b", PRICES) == 0
    assert cost_of(usage, "mystery-model", PRICES) > 0


async def test_usage_is_recorded_under_the_models_provider() -> None:
    from taleweaver_server.adapters.llm.router import RoutedLLM

    store = MemoryStore()
    local = ScriptedLLM([Answer(ok=True)], model="local/x")
    cloud = ScriptedLLM(["Rain."], model="gpt-6-luna")
    local.provider, cloud.provider = "local", "openai"
    routed = RoutedLLM({"local": local, "openai": cloud}, default="openai")
    llm = MeteredLLM(
        routed, memory_uow_factory(store), FakeClock(NOW), LIVE, user_id=uuid4(), game_id=None
    )
    await llm.structured(replace(CALL, model="local/x"), PROMPT, Answer)
    await llm.stream_text(replace(CALL, model="gpt-6-luna"), PROMPT, _ignore)
    rows = sorted((r.provider, r.model, r.cost_usd) for r in store.data.usage.values())
    assert rows[0] == ("local", "local/x", Decimal(0))
    assert rows[1][:2] == ("openai", "gpt-6-luna")
