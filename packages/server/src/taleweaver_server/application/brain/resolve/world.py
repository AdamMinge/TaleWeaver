"""The world: people and places, attitudes, secrets, travel, time and rest."""

import re

from taleweaver_engine.economy.haggle import Attitude

from taleweaver_server.domain.models import LUCK_MAX, NewBlock
from taleweaver_server.domain.plan import (
    AnswerFate,
    ChangeAttitude,
    CreateEntity,
    JoinFaction,
    MoveParty,
    PassTime,
    QuestStepOp,
    Rest,
    Reveal,
    UpdateEntity,
)
from taleweaver_server.domain.world import (
    ENTITY_ID,
    MAX_STEP_CHARS,
    MAX_STEPS,
    Entity,
    EntityKind,
    EntityStatus,
    QuestStep,
    names_a_secret,
)

from ..state import TurnState
from ._base import (
    MAX_PASS_HOURS,
    MAX_REST_HOURS,
    Applied,
    OpRejectedError,
    resolves,
)
from ._shared import (
    _change,
    _entity,
    _hours,
    _known_line,
    _pass,
    _place,
    _template_sheet,
    _touch,
)


@resolves(CreateEntity)
def _create_entity(op: CreateEntity, state: TurnState) -> Applied:
    if not re.fullmatch(ENTITY_ID, op.id):
        raise OpRejectedError(f"'{op.id}' isn't a valid id (lowercase letters, digits, hyphens)")
    if op.id in state.entities or op.id in state.party:
        raise OpRejectedError(f"id '{op.id}' is taken")
    _place(state, op.place)
    if op.template and op.kind != EntityKind.PERSON:
        raise OpRejectedError("only people have a template")
    if op.attitude != "none" and op.kind not in (EntityKind.PERSON, EntityKind.FACTION):
        raise OpRejectedError("only people and factions have an attitude")
    sheet = _template_sheet(op.template, op.id, op.name, state) if op.template else None
    entity = Entity(
        game_id=state.game.id,
        id=op.id,
        kind=op.kind,
        name=op.name,
        summary=op.summary,
        secret=op.secret,
        attitude=None if op.attitude == "none" else Attitude(op.attitude),
        place_id=op.place or None,
        sheet=sheet,
        created_turn=state.number,
        updated_turn=state.number,
    )
    state.entities[entity.id] = entity
    secret = " [secret]" if op.secret else ""
    return Applied(f"new {op.kind}: {op.name}{secret}", _known_line(entity))


_CLOSED = {
    (EntityKind.QUEST, EntityStatus.RESOLVED): "Quest completed: {}",
    (EntityKind.QUEST, EntityStatus.FAILED): "Quest failed: {}",
    (EntityKind.THREAD, EntityStatus.RESOLVED): "Lead followed: {}",
    (EntityKind.THREAD, EntityStatus.FAILED): "Lead went cold: {}",
}


@resolves(UpdateEntity)
def _update_entity(op: UpdateEntity, state: TurnState) -> Applied:
    entity = _entity(state, op.id)
    _place(state, op.place)
    update: dict[str, object] = {}
    if op.summary:
        update["summary"] = op.summary
    if op.status != "unchanged":
        update["status"] = EntityStatus(op.status)
    if op.place:
        update["place_id"] = op.place
    changed = _touch(state, entity, **update)
    closed = (
        _CLOSED.get((changed.kind, changed.status)) if changed.status != entity.status else None
    )
    lines = (_change(closed.format(changed.name)),) if closed and not changed.secret else ()
    return Applied(f"{changed.name} updated", lines)


@resolves(ChangeAttitude)
def _change_attitude(op: ChangeAttitude, state: TurnState) -> Applied:
    entity = _entity(state, op.id)
    if entity.kind == EntityKind.FACTION:
        _touch(state, entity, attitude=op.attitude)
        heard = not entity.secret and entity.attitude != op.attitude
        lines = (_change(f"Standing with {entity.name}: {op.attitude}"),) if heard else ()
        return Applied(f"the party's standing with {entity.name} is now {op.attitude}", lines)
    if entity.kind != EntityKind.PERSON:
        raise OpRejectedError(f"'{op.id}' is not a person or a faction")
    _touch(state, entity, attitude=op.attitude)
    return Applied(f"{entity.name} is now {op.attitude} towards the party")


@resolves(QuestStepOp)
def _quest_step(op: QuestStepOp, state: TurnState) -> Applied:
    quest = _entity(state, op.quest)
    if quest.kind != EntityKind.QUEST:
        raise OpRejectedError(f"'{op.quest}' is not a quest")
    if quest.status != EntityStatus.ACTIVE:
        raise OpRejectedError(f"the quest '{op.quest}' is over")
    text = " ".join(op.step.split())
    if not text or len(text) > MAX_STEP_CHARS:
        raise OpRejectedError(f"a step is 1 to {MAX_STEP_CHARS} characters")
    if not quest.secret and names_a_secret(text, state.entities.values()):
        raise OpRejectedError("the party would read this step: it can't name a [secret]")
    steps = list(quest.steps)
    at = next((i for i, s in enumerate(steps) if s.text.casefold() == text.casefold()), None)
    if at is None:
        if len(steps) >= MAX_STEPS:
            raise OpRejectedError(f"a quest has at most {MAX_STEPS} steps")
        steps.append(QuestStep(text=text, done=op.done))
    elif steps[at].done == op.done:
        raise OpRejectedError(f"that step is already {'done' if op.done else 'open'}")
    else:
        text = steps[at].text
        steps[at] = QuestStep(text=text, done=op.done)
    _touch(state, quest, steps=tuple(steps))
    if op.done:
        summary, line = f"step done on {quest.name}: {text}", f"\u2713 {quest.name}: {text}"
    else:
        summary, line = f"open step on {quest.name}: {text}", f"Next for {quest.name}: {text}"
    return Applied(summary, () if quest.secret else (_change(line),))


@resolves(JoinFaction)
def _join_faction(op: JoinFaction, state: TurnState) -> Applied:
    person = _entity(state, op.id)
    if person.kind != EntityKind.PERSON:
        raise OpRejectedError(f"'{op.id}' is not a person")
    if not op.faction:
        if person.faction_id is None:
            raise OpRejectedError(f"{person.name} belongs to no faction")
        _touch(state, person, faction_id=None)
        return Applied(f"{person.name} leaves their faction")
    faction = _entity(state, op.faction)
    if faction.kind != EntityKind.FACTION:
        raise OpRejectedError(f"'{op.faction}' is not a faction")
    if person.faction_id == faction.id:
        raise OpRejectedError(f"{person.name} already belongs to {faction.name}")
    _touch(state, person, faction_id=faction.id)
    return Applied(f"{person.name} belongs to {faction.name}")


@resolves(Reveal)
def _reveal(op: Reveal, state: TurnState) -> Applied:
    entity = _entity(state, op.id)
    if not entity.secret:
        raise OpRejectedError(f"'{op.id}' is not secret")
    revealed = _touch(state, entity, secret=False)
    return Applied(f"the party learns of {entity.name}", _known_line(revealed))


@resolves(MoveParty)
def _move_party(op: MoveParty, state: TurnState) -> Applied:
    place = _place(state, op.place)
    assert place is not None  # an id was given
    if place.secret:  # the party is there now: it's no secret to them
        place = _touch(state, place, secret=False)
    state.state = state.state.model_copy(update={"location_id": place.id})
    return Applied(f"the party is now at {place.name}", (_change(f"Now at: {place.name}"),))


@resolves(PassTime)
def _pass_time(op: PassTime, state: TurnState) -> Applied:
    after = _pass(state, _hours(op.hours, MAX_PASS_HOURS))
    return Applied(f"{op.hours} hours pass: it is day {after.day}, {after.hour:02d}:00")


@resolves(Rest)
def _rest(op: Rest, state: TurnState) -> Applied:
    hours = _hours(op.hours, MAX_REST_HOURS)
    for id, sheet in state.party.items():
        state.party[id] = sheet.model_copy(update={"hp": None, "mp": None})
    after = _pass(state, hours)
    lines = [_change("The party rests and recovers.")]
    if state.state.luck < LUCK_MAX:  # a night's rest brings a little luck back
        state.state = state.state.model_copy(update={"luck": state.state.luck + 1})
        lines.append(_change("+1 luck"))
    return Applied(
        f"the party rests {hours} hours and recovers fully: day {after.day}, {after.hour:02d}:00",
        tuple(lines),
    )


@resolves(AnswerFate)
def _answer_fate(op: AnswerFate, state: TurnState) -> Applied:
    if not state.fate:
        raise OpRejectedError("the player spent no luck on fate this turn")
    if state.fate_answer:
        raise OpRejectedError("the fate is already answered")
    if not op.accepted:
        state.fate_answer = "refused"
        why = op.reason.strip().rstrip(".") or "it can't be"
        refused = NewBlock(kind="system", text=f"Fate refused: {why}. Your luck is kept.")
        return Applied(f"the fate is refused: {why}", (refused,))
    if state.state.luck <= 0:
        raise OpRejectedError("the party has no luck left")
    state.state = state.state.model_copy(update={"luck": state.state.luck - 1})
    state.fate_answer = "accepted"
    return Applied(
        f"the fate is granted and true now: {state.fate}",
        (_change("\u2726 Fate granted: -1 luck"),),
    )
