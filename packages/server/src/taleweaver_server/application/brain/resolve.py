"""Resolve: apply a plan's operations through the rules engine, with the game's dice.

Each operation type has one resolver, registered by type (as the engine does with
effects). A resolver checks everything before it changes anything and raises `OpRejectedError`
when the operation can't happen; the operation is then dropped (its error goes to the
repair round and the narrator) and nothing it touched changes, the dice included.
"""

import re
import typing
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from taleweaver_engine.character import (
    CharacterSheet,
    effective_attribute,
    equipment_modifiers,
    from_archetype,
    from_creature,
)
from taleweaver_engine.checks import Outcome, resolve_check, resolve_opposed
from taleweaver_engine.content import Ability, Archetype, Creature, Item, Skill
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.haggle import Attitude
from taleweaver_engine.economy.prices import price_of
from taleweaver_engine.economy.rewards import coin_amount, reward_item, xp_amount
from taleweaver_engine.encounter import rate
from taleweaver_engine.progression import add_xp
from taleweaver_engine.stats import Attribute
from taleweaver_protocol import Tone

from taleweaver_server.domain.models import GameClock, NewBlock
from taleweaver_server.domain.plan import (
    DC_TIERS,
    AddCompanion,
    AwardXp,
    ChangeAttitude,
    Check,
    CreateEntity,
    GiveCoin,
    GiveItem,
    GiveRewardItem,
    MoveParty,
    OpenShop,
    Operation,
    OpposedCheck,
    OpResult,
    PassTime,
    RemoveCompanion,
    Rest,
    Reveal,
    StartCombat,
    TakeCoin,
    TakeItem,
    TeachAbility,
    TurnPlan,
    UpdateEntity,
)
from taleweaver_server.domain.world import ENTITY_ID, Entity, EntityKind, EntityStatus

from ..fight import setup_fight
from .state import TurnState

MAX_PARTY = 4
MAX_FOES = 6
MAX_WARES = 12
RATING_RUNS = 40
RATING_SEEDS = 1_000_000
MAX_COUNT = 20
MAX_PASS_HOURS = 72
MAX_REST_HOURS = 24
HOURS_PER_DAY = 24


class OpRejectedError(Exception):
    """An operation that can't happen; the message is a short sentence for the GM."""


@dataclass(frozen=True)
class Applied:
    summary: str  # for the narrator (may name secrets)
    lines: tuple[NewBlock, ...] = ()  # for the player (never names secrets)
    outcome: Outcome | None = None


@dataclass(frozen=True)
class Resolution:
    results: tuple[OpResult, ...]
    lines: tuple[NewBlock, ...]
    errors: tuple[str, ...]  # "op {index} ({op}): {message}" per dropped operation
    outcomes: dict[str, Outcome]  # every check's outcome so far, by label


Resolver = Callable[[Any, TurnState], Applied]
_RESOLVERS: dict[type, Resolver] = {}


def resolves[T](op_type: type[T]) -> Callable[[Callable[[T, TurnState], Applied]], Resolver]:
    def register(fn: Callable[[T, TurnState], Applied]) -> Resolver:
        _RESOLVERS[op_type] = fn
        return fn

    return register


def resolve(
    plan: TurnPlan, state: TurnState, round: int, *, outcomes: Mapping[str, Outcome] = {}
) -> Resolution:
    """Apply `plan` to `state` (mutated); `outcomes` holds earlier rounds' checks."""
    known = dict(outcomes)
    labels: set[str] = set()
    unrolled: set[str] = set()  # checks skipped or dropped: what hangs on them is skipped
    results: list[OpResult] = []
    lines: list[NewBlock] = []
    errors: list[str] = []
    for index, op in enumerate(plan.operations):
        snapshot = state.dice.snapshot()
        try:
            gate = op.when
            label = getattr(op, "label", None)
            if gate.check in unrolled:
                if label is not None and label not in known:
                    unrolled.add(label)
                summary = f"skipped: '{gate.check}' was never rolled"
                results.append(
                    OpResult(round=round, index=index, op=op.op, status="skipped", summary=summary)
                )
                continue
            if gate.check and gate.check not in known:
                raise OpRejectedError(f"gate on unknown check '{gate.check}'")
            if gate.check and known[gate.check] not in gate.outcomes:
                if label is not None and label not in known:
                    unrolled.add(label)
                summary = f"skipped: '{gate.check}' came out {known[gate.check]}"
                results.append(
                    OpResult(round=round, index=index, op=op.op, status="skipped", summary=summary)
                )
                continue
            if label is not None and label in labels:
                raise OpRejectedError(f"duplicate check label '{label}'")
            applied = _RESOLVERS[type(op)](op, state)
        except OpRejectedError as e:
            state.dice = Dice.restore(snapshot)  # a dropped operation rolls nothing
            label = getattr(op, "label", None)
            if label is not None and label not in known:
                unrolled.add(label)
            errors.append(f"op {index} ({op.op}): {e}")
            results.append(
                OpResult(
                    round=round,
                    index=index,
                    op=op.op,
                    status="dropped",
                    summary=f"did not happen: {e}",
                    error=str(e),
                )
            )
            continue
        if label is not None and applied.outcome is not None:
            labels.add(label)
            known[label] = applied.outcome
        lines.extend(applied.lines)
        results.append(
            OpResult(
                round=round,
                index=index,
                op=op.op,
                status="applied",
                summary=applied.summary,
                outcome=applied.outcome,
            )
        )
    return Resolution(tuple(results), tuple(lines), tuple(errors), known)


# --- shared checks ------------------------------------------------------------------


TONE_BY_OUTCOME: dict[Outcome, Tone] = {
    Outcome.CRITICAL: "good",
    Outcome.SUCCESS: "good",
    Outcome.PARTIAL: "mixed",
    Outcome.FAIL: "bad",
}


def _roll(text: str, outcome: Outcome) -> NewBlock:
    return NewBlock(kind="roll", text=text, tone=TONE_BY_OUTCOME[outcome])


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


def _bonus(
    state: TurnState, sheet: CharacterSheet, attribute: Attribute, skill_id: str
) -> tuple[int, int, str]:
    """(attribute with gear, skill rank, what was tested) for a roll ("" skill: none)."""
    skill = None
    if skill_id:
        skill = state.registry.find(Skill, skill_id)
        if skill is None:
            raise OpRejectedError(f"unknown skill '{skill_id}'")
    value = effective_attribute(sheet, attribute, equipment_modifiers(sheet, state.registry))
    rank = sheet.skills.get(skill.id, 0) if skill else 0
    return value, rank, skill.name if skill else attribute.value.title()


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


# --- checks -------------------------------------------------------------------------


@resolves(Check)
def _check(op: Check, state: TurnState) -> Applied:
    sheet = _member(state, op.who)
    value, rank, tested = _bonus(state, sheet, op.attribute, op.skill)
    r = resolve_check(state.dice, value, rank, DC_TIERS[op.dc], label=op.label)
    line = f"{sheet.name} — {tested} {r.total} vs {r.dc}: {r.outcome}"
    return Applied(f"{line} ({op.reason})", (_roll(line, r.outcome),), r.outcome)


@resolves(OpposedCheck)
def _opposed(op: OpposedCheck, state: TurnState) -> Applied:
    sheet = _member(state, op.who)
    them = _entity(state, op.against)
    if them.sheet is None:
        raise OpRejectedError(f"'{op.against}' has no sheet to roll with")
    mine = _bonus(state, sheet, op.attribute, op.skill)
    theirs = _bonus(state, them.sheet, op.their_attribute, op.their_skill)
    if them.secret:  # the party faces them now: their name is on the roll line
        them = _touch(state, them, secret=False)
    r = resolve_opposed(state.dice, mine[:2], theirs[:2], label=op.label)
    winner = sheet.name if r.attacker_wins else them.name
    line = f"{sheet.name} {r.attacker_total} vs {them.name} {r.defender_total}: {winner} wins"
    outcome = Outcome.SUCCESS if r.attacker_wins else Outcome.FAIL
    return Applied(f"{line} ({op.reason})", (_roll(line, outcome),), outcome)


# --- items, coin and XP -------------------------------------------------------------


@resolves(GiveItem)
def _give_item(op: GiveItem, state: TurnState) -> Applied:
    item, count = _item(state, op.item), _count(op.count)
    state.inventory[item.id] = state.inventory.get(item.id, 0) + count
    return Applied(f"the party gains {count} x {item.name}", (_change(f"+{count} {item.name}"),))


@resolves(TakeItem)
def _take_item(op: TakeItem, state: TurnState) -> Applied:
    item, count = _item(state, op.item), _count(op.count)
    have = state.inventory.get(item.id, 0)
    if have < count:
        raise OpRejectedError(f"the party has only {have} {item.id}")
    if have == count:
        del state.inventory[item.id]
    else:
        state.inventory[item.id] = have - count
    return Applied(f"the party loses {count} x {item.name}", (_change(f"-{count} {item.name}"),))


@resolves(GiveCoin)
def _give_coin(op: GiveCoin, state: TurnState) -> Applied:
    amount = coin_amount(op.size, state.party_level(), state.dice, state.game.rewards)
    state.state = state.state.model_copy(update={"coins": state.state.coins + amount})
    currency = state.game.currency
    return Applied(
        f"the party gains {amount} {currency} ({op.reason})", (_change(f"+{amount} {currency}"),)
    )


@resolves(TakeCoin)
def _take_coin(op: TakeCoin, state: TurnState) -> Applied:
    amount = coin_amount(op.size, state.party_level(), state.dice, state.game.rewards)
    coins = state.state.coins
    if coins < amount:
        raise OpRejectedError(f"the party can't pay {amount} (has {coins})")
    state.state = state.state.model_copy(update={"coins": coins - amount})
    currency = state.game.currency
    return Applied(
        f"the party pays {amount} {currency} ({op.reason})", (_change(f"-{amount} {currency}"),)
    )


@resolves(AwardXp)
def _award_xp(op: AwardXp, state: TurnState) -> Applied:
    xp = xp_amount(op.size, state.party_level(), state.game.rewards)
    lines = [_change(f"+{xp} XP")]
    for id, sheet in state.party.items():
        if sheet.hp == 0:
            continue
        state.party[id], gained = add_xp(sheet, xp)
        if gained:
            lines.append(_change(f"{sheet.name} reaches level {state.party[id].level}"))
    return Applied(f"each living member gains {xp} XP ({op.reason})", tuple(lines))


@resolves(GiveRewardItem)
def _give_reward_item(op: GiveRewardItem, state: TurnState) -> Applied:
    level = state.party_level()
    item = reward_item(op.size, level, state.registry, state.dice, state.game.rewards)
    if item is None:
        raise OpRejectedError("no item fits that reward")
    state.inventory[item.id] = state.inventory.get(item.id, 0) + 1
    return Applied(f"the party gains {item.name}", (_change(f"+1 {item.name}"),))


# --- the world ----------------------------------------------------------------------


def _template_sheet(template: str, id: str, name: str, state: TurnState) -> CharacterSheet:
    archetype = state.registry.find(Archetype, template)
    if archetype is not None:
        return from_archetype(archetype, id, name)
    creature = state.registry.find(Creature, template)
    if creature is not None:
        return from_creature(creature, id, name)
    raise OpRejectedError(f"unknown template '{template}'")


@resolves(CreateEntity)
def _create_entity(op: CreateEntity, state: TurnState) -> Applied:
    if not re.fullmatch(ENTITY_ID, op.id):
        raise OpRejectedError(f"'{op.id}' isn't a valid id (lowercase letters, digits, hyphens)")
    if op.id in state.entities or op.id in state.party:
        raise OpRejectedError(f"id '{op.id}' is taken")
    _place(state, op.place)
    person = op.kind == EntityKind.PERSON
    if not person and (op.attitude != "none" or op.template):
        raise OpRejectedError("only people have an attitude or a template")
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
    if entity.kind != EntityKind.PERSON:
        raise OpRejectedError(f"'{op.id}' is not a person")
    _touch(state, entity, attitude=op.attitude)
    return Applied(f"{entity.name} is now {op.attitude} towards the party")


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
    return Applied(
        f"the party rests {hours} hours and recovers fully: day {after.day}, {after.hour:02d}:00",
        (_change("The party rests and recovers."),),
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


# --- fights -------------------------------------------------------------------------


@resolves(StartCombat)
def _start_combat(op: StartCombat, state: TurnState) -> Applied:
    if state.number == 0:
        raise OpRejectedError("no fight in the opening scene")
    if state.fight is not None:
        raise OpRejectedError("only one fight can start in a turn")
    if state.state.pending_fight is not None:
        raise OpRejectedError("a fight is already going on")
    if not 1 <= len(op.foes) <= MAX_FOES:
        raise OpRejectedError(f"a fight needs 1 to {MAX_FOES} foes")
    for spec in op.foes:
        if state.registry.find(Creature, spec.creature) is None:
            raise OpRejectedError(f"unknown creature '{spec.creature}'")
    if not any(s.hp is None or s.hp > 0 for s in state.party.values()):
        raise OpRejectedError("no one in the party can fight")
    fight = setup_fight(
        state.registry,
        list(state.party.values()),
        state.inventory,
        [(spec.creature, spec.name, spec.boss) for spec in op.foes],
        state.dice.snapshot(),  # Record sets the turn's last dice, party and inventory
        can_flee=op.can_flee,
        started_turn=state.number,
        rating="",
    )
    seed = state.dice.d(RATING_SEEDS, "fight_rating")
    rating = rate(
        fight.party, fight.foes, state.registry, fight.inventory, seed=seed, runs=RATING_RUNS
    )
    state.fight = fight.model_copy(update={"rating": str(rating)})
    foes = ", ".join(sheet.name for sheet in fight.foes)
    return Applied(
        f"a {rating.label} fight begins: {foes} ({rating})", (_change("A fight begins!"),)
    )


# --- trade --------------------------------------------------------------------------


@resolves(OpenShop)
def _open_shop(op: OpenShop, state: TurnState) -> Applied:
    merchant = _entity(state, op.merchant)
    if merchant.kind != EntityKind.PERSON:
        raise OpRejectedError(f"'{op.merchant}' isn't a person")
    if merchant.status == EntityStatus.GONE:
        raise OpRejectedError(f"{merchant.name} is gone")
    if len(op.stock) > MAX_WARES:
        raise OpRejectedError(f"at most {MAX_WARES} wares")
    stock: dict[str, int] = {}
    wares: list[str] = []
    for line in op.stock:
        item = _item(state, line.item)
        count = _count(line.count)
        price = price_of(item, state.registry)
        if price <= 0:
            raise OpRejectedError(f"{item.name} has no price")
        if item.id in stock:
            raise OpRejectedError(f"{item.name} is listed twice")
        stock[item.id] = count
        wares.append(f"{item.name} \u00d7{count} at {price}")
    _touch(state, merchant, shop=stock)
    selling = ", ".join(wares) if wares else "nothing (buying only)"
    lines = () if merchant.secret else (_change(f"{merchant.name} will trade — /shop"),)
    return Applied(f"{merchant.name} trades: {selling}", lines)


_MISSING = [
    t.__name__ for t in typing.get_args(typing.get_args(Operation)[0]) if t not in _RESOLVERS
]
if _MISSING:  # every operation the model may send must have a resolver
    raise TypeError(f"no resolver for: {', '.join(_MISSING)}")
