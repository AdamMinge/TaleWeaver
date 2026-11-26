"""Reward tiers (new in TaleWeaver): the GM names a size, the engine sets the amount.

Coin, fees and bribes use the coin table; XP its own; reward items are picked by price.
Amounts scale with the party's level. Packs may override the tables in their manifest.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, field_validator

from ..content import Item
from ..dice import Dice
from ..registry import Registry
from .prices import price_of

COIN_VARIANCE_PCT = 20
ITEM_BAND = (0.5, 1.5)  # reward items cost 50-150% of the tier's coin amount


class RewardTier(StrEnum):
    TRIVIAL = "trivial"
    SMALL = "small"
    FAIR = "fair"
    LARGE = "large"
    HOARD = "hoard"


class RewardTables(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    coin: dict[RewardTier, int]  # per party level
    xp: dict[RewardTier, int]  # per party level

    @field_validator("coin", "xp")
    @classmethod
    def _every_tier(cls, v: dict[RewardTier, int]) -> dict[RewardTier, int]:
        missing = [t.value for t in RewardTier if t not in v]
        if missing:
            raise ValueError(f"missing tiers: {', '.join(missing)}")
        return v


DEFAULT_REWARDS = RewardTables(
    coin={
        RewardTier.TRIVIAL: 2,
        RewardTier.SMALL: 10,
        RewardTier.FAIR: 30,
        RewardTier.LARGE: 80,
        RewardTier.HOARD: 250,
    },
    xp={
        RewardTier.TRIVIAL: 5,
        RewardTier.SMALL: 15,
        RewardTier.FAIR: 40,
        RewardTier.LARGE: 80,
        RewardTier.HOARD: 150,
    },
)


def coin_amount(
    tier: RewardTier, level: int, dice: Dice, tables: RewardTables = DEFAULT_REWARDS
) -> int:
    """Coin for a reward, fee or bribe of this size at this level (+/-20%)."""
    return max(1, round(dice.variance(tables.coin[tier] * level, COIN_VARIANCE_PCT)))


def xp_amount(tier: RewardTier, level: int, tables: RewardTables = DEFAULT_REWARDS) -> int:
    return tables.xp[tier] * level


def reward_item(
    tier: RewardTier,
    level: int,
    registry: Registry,
    dice: Dice,
    tables: RewardTables = DEFAULT_REWARDS,
) -> Item | None:
    """An item worth about the tier's coin: one priced 50-150% of it, else the dearest
    affordable one; only items up to the party's level; None when there is nothing."""
    target = tables.coin[tier] * level
    low, high = ITEM_BAND[0] * target, ITEM_BAND[1] * target
    priced = [
        (item, price)
        for item in registry.all_of(Item)
        if item.level <= level and (price := price_of(item, registry)) > 0
    ]
    in_band = [item for item, price in priced if low <= price <= high]
    if in_band:
        return in_band[dice.d(len(in_band), "reward item") - 1]
    affordable = [(item, price) for item, price in priced if price <= high]
    return max(affordable, key=lambda ip: ip[1])[0] if affordable else None
