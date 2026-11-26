from combat_helpers import combatant, fighter, state_of
from engine_helpers import make_registry
from taleweaver_engine.combat.statuses import (
    add_status,
    decrement_statuses,
    has_skip_turn,
    remove_statuses,
)
from taleweaver_engine.content import Status

BLEED = Status(
    id="bleed", stacking="intensity", max_stacks=3, duration=3, modifiers={"defense": -1}
)
SLOW = Status(id="slow", duration=2, modifiers={"speed": -2})
CURSE = Status(id="curse", stacking="stack_duration", duration=2)
STUN = Status(id="stun", skip_turn=True)
HASTE = Status(id="haste", negative=False, modifiers={"speed": 4})
REG = make_registry(BLEED, SLOW, CURSE, STUN, HASTE)


def setup() -> tuple:  # type: ignore[type-arg]
    c = combatant(fighter("hero", might=4), "party", REG)
    return c, state_of(c)


def test_stacking_modes() -> None:
    c, s = setup()
    add_status(s, c, SLOW, 2)
    add_status(s, c, SLOW, 1)
    add_status(s, c, CURSE, 2)
    add_status(s, c, CURSE, 3)
    for _ in range(4):
        add_status(s, c, BLEED, 3)
    durations = {a.status.id: (a.duration, a.stacks) for a in c.statuses}
    assert durations == {"slow": (2, 1), "curse": (5, 1), "bleed": (3, 3)}
    assert s.log[0].kind == "status_applied"
    assert s.log[0].text == "Hero is afflicted with Slow."


def test_positive_status_text() -> None:
    c, s = setup()
    add_status(s, c, HASTE, 1)
    assert s.log[-1].text == "Hero gains Haste."


def test_intensity_multiplies_modifiers() -> None:
    c, s = setup()
    base = c.stats().defense
    add_status(s, c, BLEED, 3)
    add_status(s, c, BLEED, 3)
    assert c.modifiers()["defense"] == -2
    assert c.stats().defense == base - 2


def test_decrement_expires_and_clears_shield() -> None:
    c, s = setup()
    add_status(s, c, SLOW, 1)
    c.shield, c.shield_turns = 10, 1
    decrement_statuses(s, c)
    assert c.statuses == []
    assert (c.shield, c.shield_turns) == (0, 0)
    assert (s.log[-1].kind, s.log[-1].text) == ("status_expired", "Slow wears off Hero.")


def test_remove_all_negative_keeps_positive() -> None:
    c, s = setup()
    add_status(s, c, SLOW, 2)
    add_status(s, c, HASTE, 2)
    remove_statuses(s, c, "all_negative")
    assert [a.status.id for a in c.statuses] == ["haste"]


def test_skip_turn() -> None:
    c, s = setup()
    assert not has_skip_turn(c)
    add_status(s, c, STUN, 1)
    assert has_skip_turn(c)


def test_from_sheet_reads_current_hp_mp() -> None:
    full = combatant(fighter("a", might=4), "party", REG)
    hurt = combatant(fighter("b", hp=7, mp=2), "party", REG)
    assert (full.hp, full.mp) == (full.stats().max_hp, full.stats().max_mp)
    assert (hurt.hp, hurt.mp) == (7, 2)
