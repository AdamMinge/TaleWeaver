"""Effect resolvers: what each effect type does in a fight (one rule per type)."""

from dataclasses import dataclass
from functools import singledispatch
from typing import Literal

from ..content import Affinity, Item, Source, Status
from ..dice import Dice
from ..effects import (
    ApplyStatusEffect,
    DamageEffect,
    EffectBase,
    EscapeEffect,
    HealEffect,
    ModifyStatEffect,
    RemoveStatusEffect,
    RestoreResourceEffect,
    ReviveEffect,
    ShieldEffect,
    TimelineShiftEffect,
)
from ..registry import Registry
from ..stats import Attribute, heal_amount, scaling_bonus
from .combatant import Combatant
from .resolve import apply_damage, compute_damage
from .state import CombatState
from .statuses import add_status, remove_statuses
from .timeline import STANDARD_DELAY, delay_ticks, push_back


@dataclass(slots=True)
class EffectContext:
    dice: Dice
    registry: Registry
    state: CombatState
    user: Combatant
    target: Combatant
    crit: bool = False
    from_status: bool = False
    stacks: int = 1
    weakness_hit: bool = False


@singledispatch
def resolve(effect: EffectBase, ctx: EffectContext, target: Combatant) -> None:
    raise TypeError(f"no resolver for {type(effect).__name__}")


def apply_effect(effect: EffectBase, ctx: EffectContext) -> None:
    target = ctx.user if effect.on == "self" else ctx.target
    if not target.alive and not isinstance(effect, ReviveEffect):
        return
    resolve(effect, ctx, target)


def _attr_bonus(user: Combatant, scales_with: Attribute | None) -> int:
    return scaling_bonus(user.attribute(scales_with)) if scales_with is not None else 0


@resolve.register
def _damage(effect: DamageEffect, ctx: EffectContext, target: Combatant) -> None:
    state = ctx.state
    source = ctx.registry.get(Source, effect.source)
    result = compute_damage(
        ctx.dice,
        ctx.user,
        target,
        power=effect.power + effect.power_per_stack * ctx.stacks,
        source=source,
        scales_with=effect.scales_with,
        ignore_defense=effect.ignore_defense,
        crit=ctx.crit,
        from_status=ctx.from_status,
    )
    before = target.hp
    apply_damage(target, result)
    if result.affinity != Affinity.NORMAL:
        state.known_affinities.add((target.sheet.creature_id or target.sheet.id, source.id))
    if result.affinity == Affinity.ABSORB:
        state.emit(
            "heal",
            f"{target.name} absorbs {source.id} and recovers {target.hp - before} HP.",
            target=target.id,
            amount=target.hp - before,
            source=source.id,
        )
        return
    state.emit(
        "damage",
        f"{target.name} takes {result.amount} {source.id} damage.",
        target=target.id,
        amount=result.amount,
        source=source.id,
        affinity=result.affinity.value,
        shielded=result.shielded,
        crit=ctx.crit,
    )
    if result.affinity == Affinity.WEAK and not ctx.from_status:
        ctx.weakness_hit = True
        state.emit(
            "weakness", f"{target.name} is weak to {source.id}!", target=target.id, source=source.id
        )
    if target.hp == 0:
        state.emit("defeated", f"{target.name} is defeated.", target=target.id)
        target.statuses.clear()
        target.shield = 0
        target.shield_turns = 0


@resolve.register
def _heal(effect: HealEffect, ctx: EffectContext, target: Combatant) -> None:
    scale = effect.scales_with
    amount = heal_amount(effect.power, None if scale is None else ctx.user.attribute(scale))
    before = target.hp
    target.hp = min(target.stats().max_hp, target.hp + amount)
    ctx.state.emit(
        "heal",
        f"{target.name} recovers {target.hp - before} HP.",
        target=target.id,
        amount=target.hp - before,
    )


@resolve.register
def _apply_status(effect: ApplyStatusEffect, ctx: EffectContext, target: Combatant) -> None:
    status = ctx.registry.get(Status, effect.status)
    if ctx.dice.percent(effect.chance):
        add_status(ctx.state, target, status, effect.duration or status.duration)
    else:
        ctx.state.emit(
            "status_resisted",
            f"{target.name} resists {status.name}.",
            target=target.id,
            status=status.id,
        )


@resolve.register
def _remove_status(effect: RemoveStatusEffect, ctx: EffectContext, target: Combatant) -> None:
    remove_statuses(ctx.state, target, effect.status)


@resolve.register
def _modify_stat(effect: ModifyStatEffect, ctx: EffectContext, target: Combatant) -> None:
    status = Status(
        id=f"mod_{effect.stat}_{'up' if effect.amount > 0 else 'down'}",
        name=f"{effect.stat} {effect.amount:+d}",
        negative=effect.amount < 0,
        stacking="refresh",
        duration=effect.duration,
        modifiers={effect.stat: effect.amount},
    )
    existing = next((a for a in target.statuses if a.status.id == status.id), None)
    if existing is not None:
        old = next(iter(existing.status.modifiers.values()))
        if abs(effect.amount) > abs(old):
            existing.status = status
        existing.duration = max(existing.duration, effect.duration)
        return
    add_status(ctx.state, target, status, effect.duration)


@resolve.register
def _shield(effect: ShieldEffect, ctx: EffectContext, target: Combatant) -> None:
    target.shield = max(target.shield, effect.amount + _attr_bonus(ctx.user, effect.scales_with))
    target.shield_turns = effect.duration


@resolve.register
def _timeline_shift(effect: TimelineShiftEffect, ctx: EffectContext, target: Combatant) -> None:
    push_back(target, effect.amount, ctx.state.now)


@resolve.register
def _restore(effect: RestoreResourceEffect, ctx: EffectContext, target: Combatant) -> None:
    target.mp = min(target.stats().max_mp, target.mp + effect.amount)


@resolve.register
def _revive(effect: ReviveEffect, ctx: EffectContext, target: Combatant) -> None:
    if target.alive:
        return
    target.hp = max(1, target.stats().max_hp * effect.hp_pct // 100)
    target.next_turn_at = ctx.state.now + delay_ticks(STANDARD_DELAY, target.stats().speed)
    ctx.state.emit("revived", f"{target.name} is revived.", target=target.id, hp=target.hp)


@resolve.register
def _escape(effect: EscapeEffect, ctx: EffectContext, target: Combatant) -> None:
    if ctx.state.can_flee:
        ctx.state.outcome = "fled"
        ctx.state.emit("flee", "The party escapes!")


def tick_statuses(
    state: CombatState,
    dice: Dice,
    registry: Registry,
    c: Combatant,
    when: Literal["turn_start", "turn_end"],
) -> None:
    for active in list(c.statuses):
        if active.status.tick != when:
            continue
        for effect in active.status.effects:
            ctx = EffectContext(
                dice=dice,
                registry=registry,
                state=state,
                user=c,
                target=c,
                from_status=True,
                stacks=active.stacks,
            )
            apply_effect(effect, ctx)
        if not c.alive:
            break
        state.emit(
            "status_tick",
            f"{active.status.name} affects {c.name}.",
            target=c.id,
            status=active.status.id,
        )
    if not c.alive:
        return
    for item_id in list(c.sheet.equipment.values()):
        for trigger in registry.get(Item, item_id).triggers:
            if trigger.event == when:
                apply_effect(
                    trigger.effect,
                    EffectContext(dice=dice, registry=registry, state=state, user=c, target=c),
                )
