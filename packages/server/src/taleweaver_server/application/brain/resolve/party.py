"""The party: companions joining and leaving, abilities taught."""

from taleweaver_engine.content import Ability

from taleweaver_server.domain.plan import (
    AddCompanion,
    RemoveCompanion,
    TeachAbility,
)
from taleweaver_server.domain.world import EntityKind

from ..state import TurnState
from ._base import (
    MAX_PARTY,
    Applied,
    OpRejectedError,
    resolves,
)
from ._shared import (
    _change,
    _entity,
    _member,
    _touch,
)


@resolves(AddCompanion)
def _add_companion(op: AddCompanion, state: TurnState) -> Applied:
    entity = _entity(state, op.id)
    if op.id in state.party:
        raise OpRejectedError(f"'{op.id}' is already in the party")
    if entity.kind != EntityKind.PERSON or entity.sheet is None:
        raise OpRejectedError(f"'{op.id}' can't join: only people with a sheet can")
    if len(state.party) >= MAX_PARTY:
        raise OpRejectedError(f"the party is full ({MAX_PARTY})")
    sheet = entity.sheet
    if entity.secret:
        entity = _touch(state, entity, secret=False)
    state.party[op.id] = sheet.model_copy(update={"id": op.id})
    return Applied(f"{entity.name} joins the party", (_change(f"{entity.name} joins the party"),))


@resolves(RemoveCompanion)
def _remove_companion(op: RemoveCompanion, state: TurnState) -> Applied:
    sheet = _member(state, op.id)
    if op.id == state.hero_id:
        raise OpRejectedError("the hero can't leave the party")
    del state.party[op.id]
    entity = state.entities.get(op.id)
    if entity is not None:  # they keep their sheet (and what they learned) in the world
        _touch(state, entity, sheet=sheet, place_id=state.state.location_id)
    return Applied(f"{sheet.name} leaves the party", (_change(f"{sheet.name} leaves the party"),))


@resolves(TeachAbility)
def _teach_ability(op: TeachAbility, state: TurnState) -> Applied:
    sheet = _member(state, op.who)
    ability = state.registry.find(Ability, op.ability)
    if ability is None:
        raise OpRejectedError(f"unknown ability '{op.ability}'")
    if ability.id in sheet.known_abilities:
        raise OpRejectedError(f"{sheet.name} already knows {ability.name}")
    state.party[op.who] = sheet.model_copy(
        update={"known_abilities": (*sheet.known_abilities, ability.id)}
    )
    line = f"{sheet.name} can now learn {ability.name}"
    return Applied(line, (_change(line),))
