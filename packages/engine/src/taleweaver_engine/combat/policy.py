"""The rule-based action policy for enemies (and for the party in auto fights)."""

from ..budget import cost_of
from ..content import Ability, Affinity, AiStyle
from ..effects import DamageEffect, HealEffect
from .actions import AbilityAction, Action, AttackAction
from .combatant import Combatant
from .engine import CombatEngine

HEAL_THRESHOLD_PCT = 40
ABILITY_CHANCE_PCT = 50


def _cost(engine: CombatEngine, action: AbilityAction) -> float:
    return cost_of(engine.registry.get(Ability, action.ability), engine.registry).total


def _damage_sources(engine: CombatEngine, action: AbilityAction) -> list[str]:
    ability = engine.registry.get(Ability, action.ability)
    return [e.source for e in ability.effects if isinstance(e, DamageEffect)]


def _includes(action: AbilityAction, target: Combatant) -> bool:
    # random_enemy abilities carry no explicit targets and may land on anyone.
    return not action.targets or target.id in action.targets


def _heal(engine: CombatEngine, actor: Combatant, legal: list[Action]) -> Action | None:
    heals: dict[str, list[AbilityAction]] = {}
    for a in legal:
        if not isinstance(a, AbilityAction) or len(a.targets) != 1:
            continue
        ability = engine.registry.get(Ability, a.ability)
        if any(isinstance(e, HealEffect) for e in ability.effects) and not any(
            isinstance(e, DamageEffect) for e in ability.effects
        ):
            heals.setdefault(a.targets[0], []).append(a)
    needy = [
        c
        for c in engine.state.allies_of(actor)
        if c.id in heals and c.hp * 100 < HEAL_THRESHOLD_PCT * c.stats().max_hp
    ]
    if not needy:
        return None
    ally = min(needy, key=lambda c: c.hp / c.stats().max_hp)
    return max(heals[ally.id], key=lambda a: _cost(engine, a))


def _pick_target(engine: CombatEngine, actor: Combatant) -> Combatant | None:
    opponents = engine.state.opponents_of(actor)
    if not opponents:
        return None
    if actor.sheet.ai == AiStyle.PACK_HUNTER:
        return min(opponents, key=lambda c: c.hp)
    if actor.sheet.ai == AiStyle.BRUTE:
        return max(opponents, key=lambda c: c.hp)
    return opponents[engine.dice.d(len(opponents), "ai_target") - 1]


def choose_action(engine: CombatEngine, actor: Combatant) -> Action:
    legal = engine.legal_actions(actor)
    healing = _heal(engine, actor, legal)
    if healing is not None:
        return healing
    target = _pick_target(engine, actor)
    if target is None:
        raise RuntimeError("choose_action called with no living opponents")
    damaging = [
        a
        for a in legal
        if isinstance(a, AbilityAction) and _damage_sources(engine, a) and _includes(a, target)
    ]
    # Enemies know every affinity; random-target abilities can't be aimed.
    weak = [
        a
        for a in damaging
        if a.targets
        and any(target.affinity(s) == Affinity.WEAK for s in _damage_sources(engine, a))
    ]
    if weak:
        return max(weak, key=lambda a: _cost(engine, a))
    use_ability = actor.sheet.ai == AiStyle.CASTER or engine.dice.percent(
        ABILITY_CHANCE_PCT, "ai_ability"
    )
    if use_ability and damaging:
        return max(damaging, key=lambda a: _cost(engine, a))
    return AttackAction(target.id)
