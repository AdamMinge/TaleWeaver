"""What the player sees of a fight: each choice's label (and, since 1.10, its action and
target), the combatants with what's known of them, and the screen. Pure: it reads the
engine and the stored fight, and changes nothing."""

from collections.abc import Sequence
from typing import TYPE_CHECKING
from uuid import UUID

from taleweaver_engine.combat import (
    AbilityAction,
    Action,
    AttackAction,
    Combatant,
    CombatEngine,
    DefendAction,
    FleeAction,
    ItemAction,
)
from taleweaver_engine.combat.combatant import ActiveStatus
from taleweaver_engine.content import Ability, Affinity, Item, Source
from taleweaver_protocol import FightChoice, FightCombatant, FightView, ScreenState

from . import fight_approach
from .pictures.paths import combatant_picture

if TYPE_CHECKING:
    from .fight import PendingFight

PREVIEW = 8
LOG_LINES = 30  # most log lines a screen carries
SHOWN_AFFINITIES = (Affinity.WEAK, Affinity.RESIST, Affinity.IMMUNE, Affinity.ABSORB)


def _names(engine: CombatEngine, ids: Sequence[str]) -> str:
    return ", ".join(engine.state.by_id(i).name for i in ids)


def _target_of(engine: CombatEngine, actor: Combatant, targets: Sequence[str]) -> str:
    """`A, B`, `all foes` / `all allies` for a whole side (two or more), or "" for none."""
    if not targets:
        return ""
    for group, side in (
        ("all foes", engine.state.opponents_of(actor)),
        ("all allies", engine.state.allies_of(actor)),
    ):
        if len(targets) > 1 and set(targets) == {c.id for c in side}:
            return group
    return _names(engine, targets)


def _aimed(engine: CombatEngine, actor: Combatant, name: str, targets: Sequence[str]) -> str:
    """`name on A, B`, or `name → all foes` / `→ all allies` for a whole side (two or more)."""
    target = _target_of(engine, actor, targets)
    if not target:
        return name
    return (
        f"{name} → {target}"
        if target.startswith("all ") and len(targets) > 1
        else f"{name} on {target}"
    )


def action_label(engine: CombatEngine, actor: Combatant, action: Action) -> str:
    registry = engine.registry
    match action:
        case AttackAction(target):
            return f"Attack {engine.state.by_id(target).name}"
        case AbilityAction(ability, targets):
            return _aimed(engine, actor, registry.get(Ability, ability).name, targets)
        case ItemAction(item, targets):
            return _aimed(engine, actor, f"Use {registry.get(Item, item).name}", targets)
        case DefendAction():
            return "Defend"
        case FleeAction():
            return "Flee"


def _one(targets: Sequence[str]) -> str:
    """The one combatant targeted, or "" for none (random) or several (a whole side)."""
    return targets[0] if len(targets) == 1 else ""


def _what(engine: CombatEngine, actor: Combatant, action: Action) -> dict[str, str]:
    """The action a choice belongs to, its name, and whom it targets (since 1.10)."""
    registry = engine.registry
    match action:
        case AttackAction(target):
            return {
                "action": "attack",
                "action_label": "Attack",
                "target": engine.state.by_id(target).name,
                "target_id": target,
            }
        case AbilityAction(ability, targets):
            name = registry.get(Ability, ability).name
            return {
                "action": f"ability:{ability}",
                "action_label": name,
                "target": _target_of(engine, actor, targets),
                "target_id": _one(targets),
            }
        case ItemAction(item, targets):
            name = f"Use {registry.get(Item, item).name}"
            return {
                "action": f"item:{item}",
                "action_label": name,
                "target": _target_of(engine, actor, targets),
                "target_id": _one(targets),
            }
        case DefendAction():
            return {"action": "defend", "action_label": "Defend", "target": ""}
        case FleeAction():
            return {"action": "flee", "action_label": "Flee", "target": ""}


def _choice(engine: CombatEngine, actor: Combatant, index: int, action: Action) -> FightChoice:
    label = action_label(engine, actor, action)
    what = _what(engine, actor, action)
    match action:
        case AbilityAction(ability_id):
            ability = engine.registry.get(Ability, ability_id)
            cost = ability.cost
            parts = [f"{cost.mp} MP"] if cost.mp else []
            parts += [f"{cost.hp} HP"] if cost.hp else []
            parts += [f"cooldown {cost.cooldown}"] if cost.cooldown else []
            parts += [ability.description] if ability.description else []
            return FightChoice(
                index=index, label=label, group="abilities", detail=" · ".join(parts), **what
            )
        case ItemAction(item):
            left = engine.state.inventory.get(item, 0)
            return FightChoice(
                index=index, label=label, group="items", detail=f"{left} left", **what
            )
    return FightChoice(index=index, label=label, **what)


def _known(engine: CombatEngine, c: Combatant) -> list[str]:
    """What the party has learned of an enemy's affinities: "weak: Fire"."""
    if c.side != "enemy":
        return []
    kind = c.sheet.creature_id or c.sheet.id
    found = []
    for known_kind, source_id in sorted(engine.state.known_affinities):
        affinity = c.affinity(source_id)
        if known_kind == kind and affinity in SHOWN_AFFINITIES:
            source = engine.registry.find(Source, source_id)
            found.append(f"{affinity.value}: {source.name if source else source_id}")
    return found


def _status(s: ActiveStatus) -> str:
    return f"{s.status.name} \u00d7{s.stacks}" if s.stacks > 1 else s.status.name


def _combatant(
    engine: CombatEngine, c: Combatant, bosses: frozenset[str], game_id: UUID
) -> FightCombatant:
    stats = c.stats()
    return FightCombatant(
        id=c.id,
        name=c.name,
        side=c.side,
        hp=c.hp,
        max_hp=stats.max_hp,
        mp=c.mp,
        max_mp=stats.max_mp,
        alive=c.alive,
        boss=c.id in bosses,
        statuses=[_status(s) for s in c.statuses],
        known=_known(engine, c),
        picture=combatant_picture(game_id, c.sheet, c.side),
    )


def fight_view(
    engine: CombatEngine, actor: Combatant | None, fight: "PendingFight", game_id: UUID
) -> FightView:
    meeting = not fight.opened  # the party chooses how to meet it, before anyone moves
    playing = not meeting and actor is not None and actor.side == "party" and not engine.is_over
    legal = engine.legal_actions(actor) if playing and actor is not None else []
    order = engine.preview(PREVIEW)
    taunts = [e.text for e in engine.state.log if e.kind == "say"]
    choices = (
        fight_approach.choices(fight, engine.registry)
        if meeting
        else [_choice(engine, actor, i, a) for i, a in enumerate(legal) if actor is not None]
    )
    return FightView(
        actor=actor.name if playing and actor is not None else "",
        combatants=[_combatant(engine, c, fight.bosses, game_id) for c in engine.state.combatants],
        next_up=[engine.state.by_id(i).name for i in order],
        choices=choices,
        log=[e.text for e in engine.state.log[fight.seen :]][-LOG_LINES:],
        outcome=engine.state.outcome or "",
        rating=fight.rating,
        step=-1 if meeting else len(fight.moves),
        turn_order=order,
        taunt=taunts[-1] if taunts else "",
        approach=meeting,
    )


def screen(
    engine: CombatEngine, actor: Combatant | None, fight: "PendingFight", game_id: UUID
) -> ScreenState:
    return ScreenState(screen="fight", view=fight_view(engine, actor, fight, game_id))
