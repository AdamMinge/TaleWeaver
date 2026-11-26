from combat_helpers import FixedDice, combatant, fighter
from engine_helpers import make_registry
from taleweaver_engine.combat.timeline import (
    delay_ticks,
    initial_schedule,
    next_actor,
    preview,
    push_back,
    schedule_after_action,
)

REG = make_registry()


def test_delay_ticks() -> None:
    assert delay_ticks(100, 16) == 625
    assert delay_ticks(60, 0) == 6000


def test_initial_schedule_uses_speed_and_initiative() -> None:
    c = combatant(fighter("a", agility=3), "party", REG)  # speed 16
    initial_schedule([c], FixedDice([5]))
    assert c.next_turn_at == 630


def test_ties_break_by_speed_then_party_then_order() -> None:
    slow_party = combatant(fighter("p1"), "party", REG)  # speed 12
    fast_enemy = combatant(fighter("e1", agility=2), "enemy", REG)  # speed 14
    enemy = combatant(fighter("e2"), "enemy", REG)
    party = combatant(fighter("p2"), "party", REG)
    for c in (slow_party, fast_enemy, enemy, party):
        c.next_turn_at = 100
    assert next_actor([slow_party, fast_enemy, enemy, party]) is fast_enemy
    assert next_actor([enemy, party]) is party
    assert next_actor([slow_party, party]) is slow_party
    slow_party.hp = 0
    assert next_actor([slow_party]) is None


def test_schedule_and_push_back_never_before_now() -> None:
    c = combatant(fighter("a"), "party", REG)  # speed 12
    schedule_after_action(c, 500, 60)
    assert c.next_turn_at == 500 + 500
    push_back(c, -10_000, 700)
    assert c.next_turn_at == 700


def test_preview_steps_by_speed() -> None:
    fast = combatant(fighter("fast", agility=10), "party", REG)  # speed 30 -> 333/turn
    slow = combatant(fighter("slow"), "enemy", REG)  # speed 12 -> 833/turn
    fast.next_turn_at, slow.next_turn_at = 0, 100
    assert preview([fast, slow], 4) == ["fast", "slow", "fast", "fast"]
