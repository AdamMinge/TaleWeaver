"""The power budget: what content built from effect blocks is worth, in points.

Each effect type has one `effect_cost` rule; `cost_of` prices abilities, items and
creatures; `check_budget` compares that against `budget_for` their level.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import singledispatch

from .content import Ability, Creature, Item, Status, Targeting
from .cost_tables import AFFINITY_COST, MODIFIER_COST, TARGET_MULT, budget_for
from .effects import (
    ALL_NEGATIVE,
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
from .registry import Registry

STANDARD_DELAY = 100
SKIP_TURN_COST = 10.0
REFUND_CAP = 0.5  # a cost refunds at most half the gross
GRANT_SHARE = 0.5  # granted abilities and creature abilities count half
USE_SHARE = 0.5  # a consumable's use counts half
_EPSILON = 1e-9

Path = tuple[str, ...]


class StatusCycleError(ValueError):
    """A status (indirectly) applies itself, so its per-turn cost has no finite value."""

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(f"status reference cycle {' -> '.join(path)}")


def _modifier_cost(modifiers: Mapping[str, int]) -> float:
    return sum(MODIFIER_COST[k] * abs(v) for k, v in modifiers.items())


def status_cost_per_turn(status: Status, registry: Registry, _path: Path = ()) -> float:
    path = (*_path, status.id)
    if status.id in _path:
        raise StatusCycleError(path[_path.index(status.id) :])
    total = _modifier_cost(status.modifiers)
    total += sum(effect_cost(e, registry, path) for e in status.effects)
    return total + (SKIP_TURN_COST if status.skip_turn else 0.0)


@singledispatch
def effect_cost(effect: EffectBase, registry: Registry, _path: Path = ()) -> float:
    raise TypeError(f"no cost rule for {type(effect).__name__}")


@effect_cost.register
def _damage(effect: DamageEffect, registry: Registry, _path: Path = ()) -> float:
    return effect.power + effect.power_per_stack * 3.0 + (3.0 if effect.ignore_defense else 0.0)


@effect_cost.register
def _heal(effect: HealEffect, registry: Registry, _path: Path = ()) -> float:
    return effect.power * 0.8


@effect_cost.register
def _apply_status(effect: ApplyStatusEffect, registry: Registry, _path: Path = ()) -> float:
    status = registry.get(Status, effect.status)
    duration = effect.duration or status.duration
    return status_cost_per_turn(status, registry, _path) * duration * effect.chance / 100


@effect_cost.register
def _remove_status(effect: RemoveStatusEffect, registry: Registry, _path: Path = ()) -> float:
    return 8.0 if effect.status == ALL_NEGATIVE else 4.0


@effect_cost.register
def _modify_stat(effect: ModifyStatEffect, registry: Registry, _path: Path = ()) -> float:
    return MODIFIER_COST[effect.stat] * abs(effect.amount) * effect.duration


@effect_cost.register
def _shield(effect: ShieldEffect, registry: Registry, _path: Path = ()) -> float:
    return effect.amount * 0.8


@effect_cost.register
def _timeline_shift(effect: TimelineShiftEffect, registry: Registry, _path: Path = ()) -> float:
    return abs(effect.amount) / 10


@effect_cost.register
def _restore(effect: RestoreResourceEffect, registry: Registry, _path: Path = ()) -> float:
    return float(effect.amount)


@effect_cost.register
def _revive(effect: ReviveEffect, registry: Registry, _path: Path = ()) -> float:
    return 10 + effect.hp_pct / 5


@effect_cost.register
def _escape(effect: EscapeEffect, registry: Registry, _path: Path = ()) -> float:
    return 6.0


@dataclass
class CostBreakdown:
    total: float
    lines: list[str] = field(default_factory=list)


def _fast_delay_cost(delay: int) -> float:
    """Points charged for acting faster than the standard delay."""
    return max(0.0, (STANDARD_DELAY - delay) / 10)


def _label(effect: EffectBase) -> str:
    arg = (
        getattr(effect, "source", None)
        or getattr(effect, "status", None)
        or getattr(effect, "stat", None)
    )
    return f"{effect.effect_key}({arg})" if arg else effect.effect_key


def _effects_cost(
    effects: list[EffectBase], target: Targeting, registry: Registry, lines: list[str]
) -> float:
    """Target-directed effects x TARGET_MULT; `on: self` effects once (they resolve once)."""
    on_target = on_self = 0.0
    for e in effects:
        c = effect_cost(e, registry)
        if e.on == "self":
            on_self += c
            lines.append(f"{_label(e)} (self) {c:.1f}")
        else:
            on_target += c
            lines.append(f"{_label(e)} {c:.1f}")
    mult = TARGET_MULT[target]
    if mult != 1.0 and on_target:
        lines.append(f"x{mult:g} {target.value}")
    return on_target * mult + on_self


@singledispatch
def cost_of(entry: Ability | Item | Creature, registry: Registry) -> CostBreakdown:
    raise TypeError(f"no cost rule for {type(entry).__name__}")


@cost_of.register
def _ability_cost(a: Ability, registry: Registry) -> CostBreakdown:
    lines: list[str] = []
    gross = _effects_cost(list(a.effects), a.target, registry, lines)
    fast = _fast_delay_cost(a.cost.delay)
    if fast:
        lines.append(f"fast delay {fast:.1f}")
    gross += fast
    refund = (
        a.cost.mp * 0.8
        + a.cost.hp * 0.6
        + max(0.0, (a.cost.delay - STANDARD_DELAY) / 10)
        + a.cost.cooldown * 2
    )
    refund = min(refund, REFUND_CAP * gross)
    if refund:
        lines.append(f"refund -{refund:.1f}")
    return CostBreakdown(gross - refund, lines)


@cost_of.register
def _item_cost(item: Item, registry: Registry) -> CostBreakdown:
    lines: list[str] = []
    total = 0.0
    if item.attack:
        total += item.attack.power
        lines.append(f"attack {item.attack.power:.1f}")
    mods = _modifier_cost(item.modifiers)
    if mods:
        total += mods
        lines.append(f"modifiers {mods:.1f}")
    for t in item.triggers:
        c = effect_cost(t.effect, registry)
        total += c
        lines.append(f"{t.event} {_label(t.effect)} {c:.1f}")
    for ability_id in item.grants:
        c = GRANT_SHARE * _ability_cost(registry.get(Ability, ability_id), registry).total
        total += c
        lines.append(f"grants {ability_id} {c:.1f}")
    if item.use:
        fast = _fast_delay_cost(item.use.delay)
        effects = _effects_cost(list(item.use.effects), item.use.target, registry, [])
        c = USE_SHARE * (effects + fast)
        total += c
        lines.append(f"use {c:.1f}" + (f" (fast delay {fast:.1f})" if fast else ""))
    return CostBreakdown(total, lines)


@cost_of.register
def _creature_cost(cr: Creature, registry: Registry) -> CostBreakdown:
    attrs = 2.0 * sum(cr.attributes.model_dump().values())
    total = attrs
    lines = [f"attributes {attrs:.1f}"]
    for ability_id in cr.abilities:
        c = GRANT_SHARE * _ability_cost(registry.get(Ability, ability_id), registry).total
        total += c
        lines.append(f"{ability_id} {c:.1f}")
    for source, affinity in cr.affinities.items():
        c = AFFINITY_COST[affinity]
        total += c
        if c:
            lines.append(f"{source} {affinity.value} {c:+.1f}")
    if cr.attack:
        total += cr.attack.power
        lines.append(f"attack {cr.attack.power:.1f}")
    return CostBreakdown(total, lines)


def over_budget(entry: Ability | Item | Creature, registry: Registry) -> str | None:
    """None when within budget for its level, else why (cost breakdown), without the id."""
    breakdown = cost_of(entry, registry)
    budget = budget_for(entry.kind, entry.level)
    if breakdown.total <= budget + _EPSILON:
        return None
    return f"{breakdown.total:.1f}/{budget:.1f} points, over budget ({'; '.join(breakdown.lines)})"


def check_budget(entry: Ability | Item | Creature, registry: Registry) -> str | None:
    """`over_budget`, prefixed with the entry's id."""
    problem = over_budget(entry, registry)
    return None if problem is None else f"{entry.id}: {problem}"
