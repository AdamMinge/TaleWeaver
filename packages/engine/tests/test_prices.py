import pytest
from engine_helpers import make_registry
from taleweaver_engine.content import Attributes, Creature, Item
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.prices import buy_price, coin_drop, power_price, price_of, sell_price

POTION = Item(
    id="potion", slot="consumable", use={"target": "self", "effects": [{"heal": {"power": 20}}]}
)
SWORD = Item(id="sword", slot="main_hand", attack={"source": "slash", "power": 6})


@pytest.mark.parametrize(
    ("price", "pct", "buy", "sell"),
    [(100, -10, 90, 55), (100, 10, 110, 45), (100, 0, 100, 50), (1, -20, 1, 0), (7, 0, 7, 3)],
)
def test_buy_and_sell_with_haggle(price: int, pct: int, buy: int, sell: int) -> None:
    assert (buy_price(price, pct), sell_price(price, pct)) == (buy, sell)


def test_selling_back_never_makes_coin() -> None:
    assert all(
        sell_price(p, pct) <= buy_price(p, pct) for p in range(0, 300) for pct in (-20, 0, 10)
    )


def test_price_of_prefers_value_then_power_with_consumable_third() -> None:
    reg = make_registry(POTION, SWORD)
    assert power_price(SWORD, reg) == 60
    assert power_price(POTION, reg) == 30  # 9 points x 10 / 3
    assert price_of(SWORD, reg) == 60
    assert price_of(SWORD.model_copy(update={"value": 25}), reg) == 25


def test_coin_drop_range_and_level_default() -> None:
    ranged = Creature(id="r", level=1, attributes=Attributes(), coins=(3, 5))
    levelled = Creature(id="l", level=4, attributes=Attributes())
    d = Dice(9)
    assert all(3 <= coin_drop(ranged, d) <= 5 for _ in range(100))
    assert all(8 <= coin_drop(levelled, d) <= 24 for _ in range(100))
