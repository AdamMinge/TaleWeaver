from typing import Any

import pytest
from engine_helpers import make_registry
from taleweaver_engine.budget import (
    StatusCycleError,
    check_budget,
    cost_of,
    effect_cost,
    status_cost_per_turn,
)
from taleweaver_engine.content import Ability, Attributes, Creature, Item, Status
from taleweaver_engine.cost_tables import budget_for
from taleweaver_engine.effects import EFFECT_TYPES, parse_effect
from taleweaver_engine.registry import Registry


def test_every_effect_type_has_a_cost_rule(registry: Registry) -> None:
    samples: dict[str, dict[str, Any]] = {
        "damage": {"source": "fire"},
        "heal": {"power": 1},
        "apply_status": {"status": "guard"},
        "remove_status": {"status": "all_negative"},
        "modify_stat": {"stat": "speed", "amount": 1},
        "shield": {"amount": 1},
        "timeline_shift": {"amount": 10},
        "restore_resource": {"resource": "mp", "amount": 1},
        "revive": {"hp_pct": 50},
        "escape": {},
    }
    assert set(samples) == set(EFFECT_TYPES)
    for key, params in samples.items():
        assert effect_cost(parse_effect({key: params}), registry) >= 0


@pytest.mark.parametrize(
    ("effect", "cost"),
    [
        ({"damage": {"source": "fire", "power": 10, "ignore_defense": True}}, 13.0),
        ({"damage": {"source": "fire", "power_per_stack": 2}}, 6.0),
        ({"heal": {"power": 10}}, 8.0),
        ({"remove_status": {"status": "all_negative"}}, 8.0),
        ({"remove_status": {"status": "guard"}}, 4.0),
        ({"modify_stat": {"stat": "defense", "amount": -2, "duration": 2}}, 6.0),
        ({"shield": {"amount": 10}}, 8.0),
        ({"timeline_shift": {"amount": -30}}, 3.0),
        ({"revive": {"hp_pct": 50}}, 20.0),
        ({"escape": {}}, 6.0),
    ],
)
def test_effect_costs(effect: dict[str, Any], cost: float, registry: Registry) -> None:
    assert effect_cost(parse_effect(effect), registry) == pytest.approx(cost)


def test_apply_status_cost_scales_with_duration_and_chance() -> None:
    reg = make_registry(Status(id="slow", modifiers={"speed": -4}, duration=2))
    effect = parse_effect({"apply_status": {"status": "slow", "chance": 50}})
    assert effect_cost(effect, reg) == pytest.approx(4.0)  # 4/turn x 2 turns x 50%


def test_ability_cost_with_refund_cap() -> None:
    reg = make_registry()
    fireball = Ability(
        id="fireball",
        target="all_enemies",
        cost={"mp": 30},
        effects=[{"damage": {"source": "fire", "power": 12}}],
    )
    assert cost_of(fireball, reg).total == pytest.approx(9.0)  # 18 gross, refund capped at 9


def test_self_effects_are_not_multiplied_by_targeting() -> None:
    reg = make_registry()
    drain = Ability(
        id="drain",
        target="all_enemies",
        effects=[{"damage": {"source": "fire", "power": 4}}, {"heal": {"power": 5, "on": "self"}}],
    )
    assert cost_of(drain, reg).total == pytest.approx(4 * 1.5 + 4)


def test_item_use_is_half_price() -> None:
    reg = make_registry()
    potion = Item(
        id="potion",
        slot="consumable",
        value=10,
        use={"target": "self", "effects": [{"heal": {"power": 20}}]},
    )
    assert cost_of(potion, reg).total == pytest.approx(9.0)  # 0.5 x (16 + fast delay 2)


def test_item_grants_and_attack() -> None:
    reg = make_registry(
        Ability(id="cut", target="one_enemy", effects=[{"damage": {"source": "slash", "power": 6}}])
    )
    sword = Item(
        id="sword",
        slot="main_hand",
        value=1,
        attack={"source": "slash", "power": 5},
        grants=["cut"],
    )
    assert cost_of(sword, reg).total == pytest.approx(5 + 3)


def test_creature_cost() -> None:
    reg = make_registry()
    wolf = Creature(
        id="wolf",
        level=1,
        attributes=Attributes(might=4, agility=5, wits=1, spirit=1, presence=1),
        affinities={"fire": "weak"},
        attack={"source": "pierce", "power": 8},
    )
    assert cost_of(wolf, reg).total == pytest.approx(28.0)


def test_status_cycle_raises() -> None:
    reg = make_registry(
        Status(id="a", effects=[{"apply_status": {"status": "b"}}]),
        Status(id="b", effects=[{"apply_status": {"status": "a"}}]),
    )
    with pytest.raises(StatusCycleError) as e:
        status_cost_per_turn(reg.get(Status, "a"), reg)
    assert e.value.path == ("a", "b", "a")


def test_budget_for() -> None:
    assert (budget_for("ability", 1), budget_for("item", 2), budget_for("creature", 3)) == (
        14,
        14,
        62,
    )


def test_check_budget_message() -> None:
    reg = make_registry()
    big = Ability(
        id="big", target="one_enemy", effects=[{"damage": {"source": "fire", "power": 20}}]
    )
    small = Ability(
        id="small", target="one_enemy", effects=[{"damage": {"source": "fire", "power": 14}}]
    )
    message = check_budget(big, reg)
    assert message is not None
    assert message.startswith("big: 20.0/14.0 points, over budget (")
    assert check_budget(small, reg) is None
