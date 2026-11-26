import pytest
from engine_helpers import make_registry
from taleweaver_engine.content import Item
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.rewards import (
    DEFAULT_REWARDS,
    RewardTables,
    RewardTier,
    coin_amount,
    reward_item,
    xp_amount,
)


def trinket(id: str, value: int, level: int = 1) -> Item:
    return Item(id=id, slot="misc", value=value, level=level)


def test_default_tables() -> None:
    assert [DEFAULT_REWARDS.coin[t] for t in RewardTier] == [2, 10, 30, 80, 250]
    assert [DEFAULT_REWARDS.xp[t] for t in RewardTier] == [5, 15, 40, 80, 150]


def test_coin_amount_scales_with_level_within_variance() -> None:
    d = Dice(4)
    amounts = [coin_amount(RewardTier.FAIR, 3, d) for _ in range(100)]
    assert all(72 <= a <= 108 for a in amounts)
    assert coin_amount(RewardTier.TRIVIAL, 1, Dice(1)) >= 1


def test_xp_amount_is_deterministic() -> None:
    assert xp_amount(RewardTier.LARGE, 2) == 160


def test_reward_item_band_and_fallback() -> None:
    reg = make_registry(
        trinket("cheap", 3),
        trinket("ok1", 12),
        trinket("ok2", 14),
        trinket("dear", 40),
        trinket("high_level", 10, level=3),
    )
    picks = {reward_item(RewardTier.SMALL, 1, reg, Dice(s)).id for s in range(30)}  # type: ignore[union-attr]
    assert picks == {"ok1", "ok2"}
    fallback = reward_item(RewardTier.HOARD, 1, reg, Dice(1))
    assert fallback is not None
    assert fallback.id == "dear"
    assert reward_item(RewardTier.SMALL, 1, make_registry(), Dice(1)) is None


def test_tables_must_cover_every_tier() -> None:
    with pytest.raises(ValueError):
        RewardTables(coin={"trivial": 1}, xp=DEFAULT_REWARDS.xp)
