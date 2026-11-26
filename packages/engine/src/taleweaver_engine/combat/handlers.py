"""Action handlers: one function per action type, each returning the action's delay.

A new action needs a dataclass, a `@perform.register` handler and a line in
`CombatEngine.legal_actions`. Statement order inside handlers is behaviour: it fixes
the order of dice rolls.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import singledispatch

from ..content import Ability, DamageCategory, Item, Slot, Source, Status, Targeting
from ..dice import Dice
from ..effects import DamageEffect, EffectBase
from ..registry import GUARD_STATUS, Registry
from ..stats import Attribute
from .actions import AbilityAction, Action, AttackAction, DefendAction, FleeAction, ItemAction
from .apply import EffectContext, apply_effect
from .combatant import Combatant
from .resolve import roll_hit
from .state import CombatState
from .statuses import add_status

ATTACK_DELAY = 100
DEFEND_DELAY = 60
FLEE_DELAY = 100
FLEE_BASE_DC = 10


@dataclass(slots=True)
class TurnContext:
    state: CombatState
    registry: Registry
    dice: Dice
    actor: Combatant
    weak_targets: list[Combatant]


@singledispatch
def perform(action: Action, ctx: TurnContext) -> int:
    """Carry out `action` for `ctx.actor` and return its delay."""
    raise TypeError(f"no handler for {type(action).__name__}")


@perform.register
def _perform_attack(action: AttackAction, ctx: TurnContext) -> int:
    return _attack(ctx, ctx.state.by_id(action.target))


@perform.register
def _perform_ability(action: AbilityAction, ctx: TurnContext) -> int:
    state, actor = ctx.state, ctx.actor
    ability = ctx.registry.get(Ability, action.ability)
    actor.mp -= ability.cost.mp
    actor.hp -= ability.cost.hp
    actor.cooldowns[ability.id] = ability.cost.cooldown + 1
    state.emit("ability", f"{actor.name} uses {ability.name}.", actor=actor.id, ability=ability.id)
    _resolve(ctx, action.targets, ability.target, ability.effects)
    return ability.cost.delay


@perform.register
def _perform_item(action: ItemAction, ctx: TurnContext) -> int:
    state, actor = ctx.state, ctx.actor
    item = ctx.registry.get(Item, action.item)
    state.inventory[item.id] -= 1
    if state.inventory[item.id] <= 0:
        del state.inventory[item.id]
    state.emit("item", f"{actor.name} uses {item.name}.", actor=actor.id, item=item.id)
    if item.use is None:  # legal_actions offers only usable items
        raise TypeError(f"{item.id} has no use")
    _resolve(ctx, action.targets, item.use.target, item.use.effects)
    return item.use.delay


@perform.register
def _perform_defend(action: DefendAction, ctx: TurnContext) -> int:
    add_status(ctx.state, ctx.actor, ctx.registry.get(Status, GUARD_STATUS), 1)
    return DEFEND_DELAY


@perform.register
def _perform_flee(action: FleeAction, ctx: TurnContext) -> int:
    _flee(ctx)
    return FLEE_DELAY


def _effect_ctx(
    ctx: TurnContext, user: Combatant, target: Combatant, crit: bool = False
) -> EffectContext:
    return EffectContext(
        dice=ctx.dice, registry=ctx.registry, state=ctx.state, user=user, target=target, crit=crit
    )


def _miss(ctx: TurnContext, actor: Combatant, target: Combatant) -> None:
    ctx.state.emit("miss", f"{actor.name} misses {target.name}.", actor=actor.id, target=target.id)


def _attack(ctx: TurnContext, target: Combatant) -> int:
    actor, registry = ctx.actor, ctx.registry
    attack = actor.weapon_attack()
    source = registry.get(Source, attack.source)
    ctx.state.emit(
        "attack", f"{actor.name} attacks {target.name}.", actor=actor.id, target=target.id
    )
    hit = roll_hit(ctx.dice, actor, target, source.category == DamageCategory.MAGICAL)
    if not hit.hit:
        _miss(ctx, actor, target)
        return ATTACK_DELAY
    effect = DamageEffect(source=attack.source, power=attack.power, scales_with=attack.scales_with)
    effect_ctx = _effect_ctx(ctx, actor, target, crit=hit.crit)
    apply_effect(effect, effect_ctx)
    weakness = effect_ctx.weakness_hit
    main_hand = actor.sheet.equipment.get(Slot.MAIN_HAND)
    if main_hand is not None:
        for trigger in registry.get(Item, main_hand).triggers:
            if trigger.event == "on_hit":
                trigger_ctx = _effect_ctx(ctx, actor, target)
                apply_effect(trigger.effect, trigger_ctx)
                weakness = weakness or trigger_ctx.weakness_hit
    if weakness:
        ctx.weak_targets.append(target)
    if target.alive:
        for item_id in list(target.sheet.equipment.values()):
            for trigger in registry.get(Item, item_id).triggers:
                if trigger.event == "on_struck":
                    apply_effect(trigger.effect, _effect_ctx(ctx, target, actor))
    return ATTACK_DELAY


def _resolve(
    ctx: TurnContext,
    targets: tuple[str, ...],
    targeting: Targeting,
    effects: Sequence[EffectBase],
) -> None:
    """Target-directed effects on each target, then `on: self` effects once: only while
    the user lives, and only if some opponent was hit or none was targeted."""
    state, actor = ctx.state, ctx.actor
    self_effects = [e for e in effects if e.on == "self"]
    target_effects = [e for e in effects if e.on != "self"]
    if targeting == Targeting.RANDOM_ENEMY:
        opponents = state.opponents_of(actor)
        targets = (opponents[ctx.dice.d(len(opponents), "random_target") - 1].id,)
    damage = next((e for e in target_effects if isinstance(e, DamageEffect)), None)
    magical = (
        damage is None or ctx.registry.get(Source, damage.source).category == DamageCategory.MAGICAL
    )
    attempted = landed = False
    for target_id in targets:
        target = state.by_id(target_id)
        crit = False
        if target.side != actor.side:
            if not target.alive:
                continue
            attempted = True
            hit = roll_hit(ctx.dice, actor, target, magical)
            if not hit.hit:
                _miss(ctx, actor, target)
                continue
            landed = True
            crit = hit.crit
        effect_ctx = _effect_ctx(ctx, actor, target, crit=crit)
        for effect in target_effects:
            apply_effect(effect, effect_ctx)
        if effect_ctx.weakness_hit:
            ctx.weak_targets.append(target)
    if self_effects and actor.alive and (landed or not attempted):
        effect_ctx = _effect_ctx(ctx, actor, actor)
        for effect in self_effects:
            apply_effect(effect, effect_ctx)


def _flee(ctx: TurnContext) -> None:
    state, actor = ctx.state, ctx.actor
    enemies = [c for c in state.combatants if c.side == "enemy" and c.alive]
    dc = FLEE_BASE_DC + max((c.attribute(Attribute.AGILITY) for c in enemies), default=0)
    total = ctx.dice.d20("flee") + actor.attribute(Attribute.AGILITY)
    if total >= dc:
        state.outcome = "fled"
        state.emit(
            "flee", f"{actor.name} leads the party to escape!", actor=actor.id, total=total, dc=dc
        )
    else:
        state.emit(
            "flee_failed", f"{actor.name} fails to escape.", actor=actor.id, total=total, dc=dc
        )
