"""Prices: what items are worth, what merchants charge and pay, what creatures drop.

Strict amounts (spec 18 #1): prices come only from here; nobody overrides them.
"""

import math

from ..budget import cost_of
from ..content import Creature, Item, Slot
from ..dice import Dice
from ..registry import Registry

DEFAULT_CURRENCY = "gold"  # the coin's name when no pack names one
COIN_PER_POINT = 10  # a power point is worth this much coin
CONSUMABLE_SHARE = 3  # single-use items are worth a third of their power price
MERCHANT_PAYS_DIVISOR = 200  # merchants pay half: price x (100 - pct) / 200
COIN_DIE = 5  # creatures without a coin range drop level x d5 + level


def power_price(item: Item, registry: Registry) -> int:
    """The price its power suggests (0 for items that do nothing in a fight)."""
    price = round(cost_of(item, registry).total * COIN_PER_POINT)
    return round(price / CONSUMABLE_SHARE) if item.slot == Slot.CONSUMABLE else price


def price_of(item: Item, registry: Registry) -> int:
    """The pack's value, else the power price (GM-made items have no value)."""
    return item.value if item.value is not None else power_price(item, registry)


def buy_price(price: int, haggle_pct: int) -> int:
    """What the party pays for one: the price moved by today's haggle."""
    return math.ceil(round(price * (100 + haggle_pct) / 100, 6))


def sell_price(price: int, haggle_pct: int) -> int:
    """What a merchant pays for one: half, moved the other way by the haggle, never more
    than they would ask (buying and selling back can't make coin)."""
    return min(price * (100 - haggle_pct) // MERCHANT_PAYS_DIVISOR, buy_price(price, haggle_pct))


def coin_drop(creature: Creature, dice: Dice) -> int:
    if creature.coins is not None:
        low, high = creature.coins
        return low + dice.d(high - low + 1, "coins") - 1
    return creature.level * dice.d(COIN_DIE, "coins") + creature.level
