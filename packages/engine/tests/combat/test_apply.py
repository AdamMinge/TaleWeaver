from combat_helpers import FixedDice, combatant, fighter, state_of
from engine_helpers import make_registry
from taleweaver_engine.combat.apply import EffectContext, apply_effect, resolve, tick_statuses
from taleweaver_engine.combat.statuses import add_status
from taleweaver_engine.combat.timeline import delay_ticks
from taleweaver_engine.content import Affinity, Status
from taleweaver_engine.effects import EFFECT_TYPES, EffectBase, parse_effect

BURN = Status(
    id="burn",
    tick="turn_start",
    duration=3,
    effects=[{"damage": {"source": "fire", "power": 3, "scales_with": "might"}}],
)
SCORCH = Status(
    id="scorch", tick="turn_start", duration=3, effects=[{"damage": {"source": "fire", "power": 3}}]
)
SLOW = Status(id="slow", duration=2)
REG = make_registry(BURN, SCORCH, SLOW)


def scene(can_flee: bool = True, **target_fields: object):  # type: ignore[no-untyped-def]
    user = combatant(fighter("user", might=4, spirit=3), "party", REG)
    target = combatant(fighter("tgt", might=4, spirit=2, **target_fields), "enemy", REG)
    state = state_of(user, target)
    state.can_flee = can_flee
    ctx = EffectContext(dice=FixedDice([1]), registry=REG, state=state, user=user, target=target)
    return user, target, state, ctx


def run(effect: dict, ctx: EffectContext) -> None:  # type: ignore[type-arg]
    apply_effect(parse_effect(effect), ctx)


def test_every_effect_type_has_a_resolver() -> None:
    fallback = resolve.dispatch(EffectBase)
    assert all(resolve.dispatch(cls) is not fallback for cls in EFFECT_TYPES.values())


def test_absorb_heals_and_is_not_a_weakness() -> None:
    _, t, state, ctx = scene(affinities={"fire": Affinity.ABSORB})
    t.hp -= 20
    before = t.hp
    run({"damage": {"source": "fire", "power": 10}}, ctx)
    assert t.hp == before + 9
    assert not ctx.weakness_hit
    assert state.log[-1].kind == "heal"
    assert ("tgt", "fire") in state.known_affinities


def test_weakness_sets_the_flag_and_emits() -> None:
    _, _, state, ctx = scene(affinities={"fire": Affinity.WEAK})
    run({"damage": {"source": "fire", "power": 10}}, ctx)
    assert ctx.weakness_hit
    assert [e.kind for e in state.log] == ["damage", "weakness"]


def test_defeat_clears_statuses_and_shield() -> None:
    _, t, state, ctx = scene()
    add_status(state, t, SLOW, 2)
    t.hp, t.shield_turns = 1, 0
    run({"damage": {"source": "fire", "power": 10, "ignore_defense": True}}, ctx)
    assert (t.hp, t.statuses) == (0, [])
    assert state.log[-1].kind == "defeated"


def test_heal_is_capped() -> None:
    _, t, _, ctx = scene()
    t.hp -= 3
    run({"heal": {"power": 10}}, ctx)
    assert t.hp == t.stats().max_hp


def test_apply_status_chance() -> None:
    _, t, state, ctx = scene()
    ctx.dice = FixedDice([60])
    run({"apply_status": {"status": "slow", "chance": 50}}, ctx)
    assert state.log[-1].kind == "status_resisted"
    ctx.dice = FixedDice([50])
    run({"apply_status": {"status": "slow", "chance": 50}}, ctx)
    assert t.has_status("slow")


def test_modify_stat_keeps_the_stronger() -> None:
    _, t, _, ctx = scene()
    run({"modify_stat": {"stat": "defense", "amount": -2, "duration": 2}}, ctx)
    run({"modify_stat": {"stat": "defense", "amount": -1, "duration": 4}}, ctx)
    (active,) = t.statuses
    assert (active.status.id, active.status.modifiers["defense"], active.duration) == (
        "mod_defense_down",
        -2,
        4,
    )
    run({"modify_stat": {"stat": "defense", "amount": -3}}, ctx)
    assert t.statuses[0].status.modifiers["defense"] == -3


def test_shield_takes_the_larger_and_scales() -> None:
    _, t, _, ctx = scene()
    run({"shield": {"amount": 5, "scales_with": "spirit", "duration": 2}}, ctx)
    assert (t.shield, t.shield_turns) == (11, 2)
    run({"shield": {"amount": 3}}, ctx)
    assert (t.shield, t.shield_turns) == (11, 3)


def test_revive_only_fallen_and_reschedules() -> None:
    _, t, state, ctx = scene()
    full = t.hp
    run({"revive": {"hp_pct": 50}}, ctx)
    assert t.hp == full
    t.hp, state.now = 0, 400
    run({"revive": {"hp_pct": 50}}, ctx)
    assert t.hp == t.stats().max_hp * 50 // 100
    assert t.next_turn_at == 400 + delay_ticks(100, t.stats().speed)
    assert state.log[-1].kind == "revived"


def test_fallen_targets_ignore_other_effects() -> None:
    _, t, _, ctx = scene()
    t.hp = 0
    run({"heal": {"power": 10}}, ctx)
    assert t.hp == 0


def test_escape_respects_can_flee() -> None:
    _, _, state, ctx = scene(can_flee=False)
    run({"escape": {}}, ctx)
    assert state.outcome is None
    _, _, state, ctx = scene()
    run({"escape": {}}, ctx)
    assert state.outcome == "fled"
    assert state.log[-1].text == "The party escapes!"


def test_timeline_shift_and_restore() -> None:
    _, t, _, ctx = scene()
    t.next_turn_at = 100
    run({"timeline_shift": {"amount": 30}}, ctx)
    assert t.next_turn_at == 100 + delay_ticks(30, t.stats().speed)
    t.mp = 0
    run({"restore_resource": {"resource": "mp", "amount": 3}}, ctx)
    assert t.mp == 3


def test_tick_damage_over_time_stops_when_bearer_falls() -> None:
    _, t, state, _ = scene()
    add_status(state, t, SCORCH, 3)
    add_status(state, t, BURN, 3)
    t.hp = 1
    state.log.clear()
    tick_statuses(state, FixedDice([1]), REG, t, "turn_start")
    assert [e.kind for e in state.log] == ["damage", "defeated"]


def test_status_ticks_never_scale_with_attributes() -> None:
    _, t, state, _ = scene()
    add_status(state, t, BURN, 3)
    hp = t.hp
    tick_statuses(state, FixedDice([1]), REG, t, "turn_start")
    assert t.hp == hp - 2  # power 3 - resistance 1, no might scaling
    assert state.log[-1].kind == "status_tick"
