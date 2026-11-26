"""Hit rolls and the damage formula."""

from dataclasses import dataclass

from ..content import Affinity, DamageCategory, Source
from ..dice import Dice
from ..stats import Attribute, scaling_bonus
from .combatant import Combatant, round_half_up

CRIT_MULT = 1.5
AFFINITY_MULT = {
    Affinity.WEAK: 1.5,
    Affinity.NORMAL: 1.0,
    Affinity.RESIST: 0.5,
    Affinity.IMMUNE: 0.0,
}
NATURAL_MISS = 1
NATURAL_CRIT = 20


@dataclass
class HitResult:
    natural: int
    total: int
    evasion: int
    hit: bool
    crit: bool


@dataclass
class DamageResult:
    amount: int
    affinity: Affinity
    shielded: int = 0
    healed: int = 0


def roll_hit(dice: Dice, attacker: Combatant, target: Combatant, magical: bool) -> HitResult:
    natural = dice.d20("hit")
    total = natural + attacker.attribute(Attribute.SPIRIT if magical else Attribute.AGILITY)
    evasion = target.stats().evasion
    if natural == NATURAL_MISS:
        return HitResult(natural, total, evasion, False, False)
    if natural == NATURAL_CRIT:
        return HitResult(natural, total, evasion, True, True)
    return HitResult(natural, total, evasion, total >= evasion, False)


def compute_damage(  # noqa: PLR0913 - the damage formula's inputs, keyword-only
    dice: Dice,
    attacker: Combatant,
    target: Combatant,
    *,
    power: int,
    source: Source,
    scales_with: Attribute | None,
    ignore_defense: bool,
    crit: bool = False,
    from_status: bool = False,
) -> DamageResult:
    base = power
    if scales_with is not None and not from_status:
        base += scaling_bonus(attacker.attribute(scales_with))
    if not ignore_defense:
        stats = target.stats()
        base -= stats.defense if source.category == DamageCategory.PHYSICAL else stats.resistance
    base = max(base, 1)
    affinity = target.affinity(source.id)
    if affinity == Affinity.ABSORB:
        return DamageResult(0, affinity, healed=max(1, round_half_up(dice.variance(base))))
    if affinity == Affinity.IMMUNE:
        return DamageResult(0, affinity)
    x = (
        base
        * AFFINITY_MULT[affinity]
        * (1 + target.stats().damage_taken_pct / 100)
        * (CRIT_MULT if crit else 1)
    )
    return DamageResult(max(1, round_half_up(dice.variance(x))), affinity)


def apply_damage(target: Combatant, result: DamageResult) -> DamageResult:
    if result.affinity == Affinity.ABSORB:
        target.hp = min(target.stats().max_hp, target.hp + result.healed)
        return result
    absorbed = min(target.shield, result.amount)
    target.shield -= absorbed
    result.shielded = absorbed
    target.hp = max(0, target.hp - (result.amount - absorbed))
    return result
