"""Helpers the resolvers share: story lines, lookups in the turn's state, time."""

from typing import NamedTuple

from taleweaver_engine.character import (
    CharacterSheet,
    effective_attribute,
    equipment_modifiers,
    from_archetype,
    from_creature,
)
from taleweaver_engine.checks import Outcome
from taleweaver_engine.content import Archetype, Creature, Item, Skill
from taleweaver_engine.stats import Attribute
from taleweaver_protocol import RollView, Tone

from taleweaver_server.domain.models import GameClock, NewBlock
from taleweaver_server.domain.world import Entity, EntityKind

from ..state import TurnState
from ._base import (
    HOURS_PER_DAY,
    MAX_COUNT,
    OpRejectedError,
)

TONE_BY_OUTCOME: dict[Outcome, Tone] = {
    Outcome.CRITICAL: "good",
    Outcome.SUCCESS: "good",
    Outcome.PARTIAL: "mixed",
    Outcome.FAIL: "bad",
}


def _roll(text: str, outcome: Outcome, dice: RollView | None = None) -> NewBlock:
    return NewBlock(kind="roll", text=text, tone=TONE_BY_OUTCOME[outcome], roll=dice)


def _change(text: str) -> NewBlock:
    return NewBlock(kind="change", text=text)


def _member(state: TurnState, who: str) -> CharacterSheet:
    sheet = state.party.get(who)
    if sheet is None:
        raise OpRejectedError(f"'{who}' is not in the party")
    return sheet


def _entity(state: TurnState, id: str) -> Entity:
    entity = state.entities.get(id)
    if entity is None:
        raise OpRejectedError(f"no entity '{id}'")
    return entity


def _place(state: TurnState, id: str) -> Entity | None:
    if not id:
        return None
    place = state.entities.get(id)
    if place is None or place.kind != EntityKind.PLACE:
        raise OpRejectedError(f"'{id}' is not a place")
    return place


def _item(state: TurnState, id: str) -> Item:
    item = state.registry.find(Item, id)
    if item is None:
        raise OpRejectedError(f"unknown item '{id}'")
    return item


def _count(count: int) -> int:
    if not 1 <= count <= MAX_COUNT:
        raise OpRejectedError(f"count must be 1 to {MAX_COUNT}")
    return count


class Bonus(NamedTuple):
    """What one side adds to its die: the attribute (with gear) and the skill's rank."""

    value: int
    rank: int
    tested: str  # the skill's name, or the attribute's when there's no skill
    rows: list[tuple[str, int]]  # ("Presence", 3), ("Persuade", 1): as the dice show them


def _bonus(state: TurnState, sheet: CharacterSheet, attribute: Attribute, skill_id: str) -> Bonus:
    """What a member or person adds to a roll of `attribute` ("" skill: none)."""
    skill = None
    if skill_id:
        skill = state.registry.find(Skill, skill_id)
        if skill is None:
            raise OpRejectedError(f"unknown skill '{skill_id}'")
    value = effective_attribute(sheet, attribute, equipment_modifiers(sheet, state.registry))
    rank = sheet.skills.get(skill.id, 0) if skill else 0
    rows = [(attribute.value.title(), value)]
    if skill is not None:
        rows.append((skill.name, rank))
    return Bonus(value, rank, skill.name if skill else attribute.value.title(), rows)


def _touch(state: TurnState, entity: Entity, **update: object) -> Entity:
    changed = entity.model_copy(update={**update, "updated_turn": state.number})
    state.entities[entity.id] = changed
    return changed


def _hours(hours: int, most: int) -> int:
    if not 1 <= hours <= most:
        raise OpRejectedError(f"hours must be 1 to {most}")
    return hours


def _pass(state: TurnState, hours: int) -> GameClock:
    clock = state.state.clock
    total = (clock.day - 1) * HOURS_PER_DAY + clock.hour + hours
    after = GameClock(day=total // HOURS_PER_DAY + 1, hour=total % HOURS_PER_DAY)
    state.state = state.state.model_copy(update={"clock": after})
    return after


def _known_line(entity: Entity) -> tuple[NewBlock, ...]:
    """The player-facing line for a quest or lead the party now knows of."""
    if entity.secret:
        return ()
    if entity.kind == EntityKind.QUEST:
        return (_change(f"New quest: {entity.name}"),)
    if entity.kind == EntityKind.THREAD:
        return (_change(f"Lead: {entity.name}"),)
    return ()


def _template_sheet(template: str, id: str, name: str, state: TurnState) -> CharacterSheet:
    archetype = state.registry.find(Archetype, template)
    if archetype is not None:
        return from_archetype(archetype, id, name)
    creature = state.registry.find(Creature, template)
    if creature is not None:
        return from_creature(creature, id, name)
    raise OpRejectedError(f"unknown template '{template}'")
