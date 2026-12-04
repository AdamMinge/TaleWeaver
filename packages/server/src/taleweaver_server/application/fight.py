"""Fights: stored as their setup plus every move made, and replayed on each step.

The game's dice are seeded and the engine is deterministic, so replaying the moves rebuilds
the fight exactly: no engine state is ever serialized, and a fight survives restarts and
reconnects. A move the rule policy chose is replayed by asking the policy again (it rolls
dice too), and the replay checks it chose the same.
"""

import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator
from taleweaver_engine.character import CharacterSheet, from_creature
from taleweaver_engine.combat import (
    AbilityAction,
    Action,
    AttackAction,
    Combatant,
    CombatEngine,
    CombatResult,
    DefendAction,
    FleeAction,
    ItemAction,
    choose_action,
)
from taleweaver_engine.combat.combatant import ActiveStatus
from taleweaver_engine.content import Ability, Affinity, Creature, Item, Source
from taleweaver_engine.dice import Dice
from taleweaver_engine.progression import add_xp
from taleweaver_engine.registry import Registry
from taleweaver_protocol import (
    FightChoice,
    FightCombatant,
    FightView,
    LootItem,
    LootView,
    ScreenState,
    ServerMessage,
)

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import Game, GameStatus
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import EntityStatus

from .games import owned_game
from .views import item_rows

log = logging.getLogger(__name__)

PREVIEW = 8
LAST_LINES = 10  # of the fight's log, for the aftermath
LOG_LINES = 30  # most log lines a screen carries
MAX_LINE = 120  # a boss's shouted line, at most
SHOWN_AFFINITIES = (Affinity.WEAK, Affinity.RESIST, Affinity.IMMUNE, Affinity.ABSORB)
NO_FIGHT = "There's no fight going on."
NOT_A_CHOICE = "That isn't one of the choices."
NOT_YOUR_TURN = "It isn't the party's turn."
OUT_OF_DATE = "That screen is out of date — choose again."
CALLED_OFF = "The fight was interrupted and has been called off."
STORY_ENDED = "This story has ended."

MoveKind = Literal["attack", "ability", "item", "defend", "flee"]
ChosenBy = Literal["player", "policy", "tactician"]
Tactician = Callable[[CombatEngine, Combatant, list[Action]], Awaitable[tuple[int, str]]]
"""A boss's pick: an index into its legal actions, and a line it shouts (or "")."""
TacticianFor = Callable[[UUID, Game], Tactician]  # (owner, game): metered for that player


class StorySink(Protocol):
    """Where the aftermath's narration goes (the game master's `TurnSink` is one)."""

    async def chunk(self, text: str) -> None: ...
    async def send(self, message: ServerMessage) -> None: ...


class _NoSink:
    async def chunk(self, text: str) -> None:
        pass

    async def send(self, message: ServerMessage) -> None:
        pass


class FightError(DomainError):
    """A fight intent that can't be played; the message is for the player."""


class FightReplayError(RuntimeError):
    """The stored moves don't replay: a bug, never the player's doing."""


class Move(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    actor: str
    kind: MoveKind
    target: str = ""
    ability: str = ""
    item: str = ""
    targets: tuple[str, ...] = ()
    by: ChosenBy = "player"
    say: str = ""  # a boss's shouted line, logged before its action

    def to_action(self) -> Action:
        match self.kind:
            case "attack":
                return AttackAction(self.target)
            case "ability":
                return AbilityAction(self.ability, self.targets)
            case "item":
                return ItemAction(self.item, self.targets)
            case "defend":
                return DefendAction()
            case "flee":
                return FleeAction()

    @classmethod
    def of(cls, actor: str, action: Action, by: ChosenBy = "player", say: str = "") -> "Move":
        match action:
            case AttackAction(target):
                return cls(actor=actor, kind="attack", target=target, by=by, say=say)
            case AbilityAction(ability, targets):
                return cls(
                    actor=actor, kind="ability", ability=ability, targets=targets, by=by, say=say
                )
            case ItemAction(item, targets):
                return cls(actor=actor, kind="item", item=item, targets=targets, by=by, say=say)
            case DefendAction():
                return cls(actor=actor, kind="defend", by=by, say=say)
            case FleeAction():
                return cls(actor=actor, kind="flee", by=by, say=say)


class PendingFight(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    party: tuple[CharacterSheet, ...]
    foes: tuple[CharacterSheet, ...]
    bosses: frozenset[str]  # the engine's combatant ids ("wolf#1")
    inventory: dict[str, int]
    can_flee: bool
    dice: dict[str, Any]  # the dice at the start of the fight
    moves: tuple[Move, ...] = ()
    rating: str
    started_turn: int
    seen: int = 0  # log events the player had seen before their last choice

    @field_validator("inventory")
    @classmethod
    def _in_key_order(cls, bag: dict[str, int]) -> dict[str, int]:
        """Item choices follow the bag's order: keep it the same however it was stored
        (Postgres JSONB reorders object keys)."""
        return dict(sorted(bag.items()))


def foe_ids(foes: Sequence[CharacterSheet]) -> list[str]:
    """The ids the engine gives these foes (it numbers each sheet id: "wolf#1", "wolf#2")."""
    counts: Counter[str] = Counter()
    ids = []
    for sheet in foes:
        counts[sheet.id] += 1
        ids.append(f"{sheet.id}#{counts[sheet.id]}")
    return ids


def setup_fight(  # noqa: PLR0913 - a fight's whole setup
    registry: Registry,
    party: Sequence[CharacterSheet],
    inventory: Mapping[str, int],
    foes: Sequence[tuple[str, str, bool]],
    dice: Mapping[str, Any],
    *,
    can_flee: bool,
    started_turn: int,
    rating: str,
) -> PendingFight:
    """A new fight against `foes`: (creature id, name or "" for its own, boss)."""
    sheets = [
        from_creature(registry.get(Creature, creature), creature, name or None)
        for creature, name, _ in foes
    ]
    bosses = {id for id, (_, _, boss) in zip(foe_ids(sheets), foes, strict=True) if boss}
    return PendingFight(
        party=tuple(party),
        foes=tuple(sheets),
        bosses=frozenset(bosses),
        inventory=dict(inventory),
        can_flee=can_flee,
        dice=dict(dice),
        rating=rating,
        started_turn=started_turn,
    )


def pending_of(stored: Mapping[str, Any] | None) -> PendingFight | None:
    return PendingFight.model_validate(stored) if stored else None


def _say(engine: CombatEngine, actor: Combatant, line: str) -> None:
    engine.state.emit("say", f'{actor.name}: "{line}"', actor=actor.id)


def rebuild(fight: PendingFight, registry: Registry) -> tuple[CombatEngine, Combatant | None]:
    """The fight replayed move by move, and whose turn it is now (None once it's over)."""
    engine = CombatEngine(
        registry,
        Dice.restore(fight.dice),
        list(fight.party),
        list(fight.foes),
        inventory=fight.inventory,
        can_flee=fight.can_flee,
    )
    for n, move in enumerate(fight.moves):
        actor = engine.next_turn()
        if actor is None or actor.id != move.actor:
            got = actor.id if actor else "nobody"
            raise FightReplayError(f"move {n}: {move.actor} was stored, {got} is up")
        action = move.to_action()
        if move.by == "policy" and choose_action(engine, actor) != action:
            raise FightReplayError(f"move {n}: the policy no longer chooses {action!r}")
        if move.say:
            _say(engine, actor, move.say)
        engine.act(actor, action)
    return engine, engine.next_turn()


# --- the screen ------------------------------------------------------------------------


def _names(engine: CombatEngine, ids: Sequence[str]) -> str:
    return ", ".join(engine.state.by_id(i).name for i in ids)


def _aimed(engine: CombatEngine, actor: Combatant, name: str, targets: Sequence[str]) -> str:
    """`name on A, B`, or `name → all foes` / `→ all allies` for a whole side (two or more)."""
    if not targets:
        return name
    for group, side in (
        ("all foes", engine.state.opponents_of(actor)),
        ("all allies", engine.state.allies_of(actor)),
    ):
        if len(targets) > 1 and set(targets) == {c.id for c in side}:
            return f"{name} → {group}"
    return f"{name} on {_names(engine, targets)}"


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


def _choice(engine: CombatEngine, actor: Combatant, index: int, action: Action) -> FightChoice:
    label = action_label(engine, actor, action)
    match action:
        case AbilityAction(ability_id):
            ability = engine.registry.get(Ability, ability_id)
            cost = ability.cost
            parts = [f"{cost.mp} MP"] if cost.mp else []
            parts += [f"{cost.hp} HP"] if cost.hp else []
            parts += [f"cooldown {cost.cooldown}"] if cost.cooldown else []
            parts += [ability.description] if ability.description else []
            return FightChoice(
                index=index, label=label, group="abilities", detail=" · ".join(parts)
            )
        case ItemAction(item):
            left = engine.state.inventory.get(item, 0)
            return FightChoice(index=index, label=label, group="items", detail=f"{left} left")
    return FightChoice(index=index, label=label)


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


def _combatant(engine: CombatEngine, c: Combatant, bosses: frozenset[str]) -> FightCombatant:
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
    )


def fight_view(engine: CombatEngine, actor: Combatant | None, fight: PendingFight) -> FightView:
    playing = actor is not None and actor.side == "party" and not engine.is_over
    legal = engine.legal_actions(actor) if playing and actor is not None else []
    order = engine.preview(PREVIEW)
    taunts = [e.text for e in engine.state.log if e.kind == "say"]
    return FightView(
        actor=actor.name if playing and actor is not None else "",
        combatants=[_combatant(engine, c, fight.bosses) for c in engine.state.combatants],
        next_up=[engine.state.by_id(i).name for i in order],
        choices=[_choice(engine, actor, i, a) for i, a in enumerate(legal) if actor is not None],
        log=[e.text for e in engine.state.log[fight.seen :]][-LOG_LINES:],
        outcome=engine.state.outcome or "",
        rating=fight.rating,
        step=len(fight.moves),
        turn_order=order,
        taunt=taunts[-1] if taunts else "",
    )


def screen(engine: CombatEngine, actor: Combatant | None, fight: PendingFight) -> ScreenState:
    return ScreenState(screen="fight", view=fight_view(engine, actor, fight))


# --- the end of a fight ----------------------------------------------------------------


@dataclass(frozen=True)
class Settlement:
    sheets: tuple[CharacterSheet, ...]  # the members who stay, as they come out of it
    removed: tuple[str, ...]  # ids of companions who fell for good
    fallen: tuple[str, ...]  # names of everyone who went down
    level_ups: tuple[str, ...]  # "Mira reaches level 2"
    game_over: bool


def settle(result: CombatResult, *, hero_id: str, permadeath: bool) -> Settlement:
    """What a finished fight does to the party: XP for who stood, the fallen get up or go."""
    sheets: list[CharacterSheet] = []
    removed: list[str] = []
    fallen: list[str] = []
    level_ups: list[str] = []
    game_over = permadeath and result.outcome == "defeat"
    for sheet in result.party:
        if (sheet.hp or 0) > 0:
            grown, gained = add_xp(sheet, result.xp) if result.xp else (sheet, 0)
            if gained:
                level_ups.append(f"{grown.name} reaches level {grown.level}")
            sheets.append(grown)
            continue
        fallen.append(sheet.name)
        if not permadeath:
            sheets.append(sheet.model_copy(update={"hp": 1}))
        elif sheet.id == hero_id:
            game_over = True
            sheets.append(sheet)
        else:
            removed.append(sheet.id)
    return Settlement(tuple(sheets), tuple(removed), tuple(fallen), tuple(level_ups), game_over)


@dataclass(frozen=True)
class FightEnd:
    outcome: Literal["victory", "defeat", "fled"]
    xp: int
    loot: tuple[str, ...]  # item ids, one per item
    coins: int
    fallen: tuple[str, ...]
    level_ups: tuple[str, ...]
    game_over: bool
    foes: tuple[str, ...] = ()  # names, as the fight showed them
    log: tuple[str, ...] = ()  # the fight's last lines


Aftermath = Callable[[UUID, UUID, FightEnd, StorySink], Awaitable[None]]
"""Tell and record how a fight ended (game, owner, end, sink); it never raises."""


@dataclass(frozen=True)
class FightStep:
    screen: ScreenState
    ended: FightEnd | None
    loot: ScreenState | None = None  # after a win with something to show


def fight_loot(end: FightEnd, registry: Registry, currency: str) -> LootView | None:
    """What a won fight dropped, for the loot screen; None when there's nothing to show."""
    if end.outcome != "victory" or not (end.loot or end.coins):
        return None
    items = []
    for item_id, count in Counter(end.loot).items():  # in the order they dropped
        item = registry.find(Item, item_id)
        name, rows = (item.name, item_rows(item, registry)) if item else (item_id, [])
        items.append(LootItem(name=name, count=count, rows=rows))
    return LootView(items=items, coins=end.coins, currency=currency)


async def _finish(uow: UnitOfWork, game_id: UUID, engine: CombatEngine) -> FightEnd:
    """Apply a finished fight: sheets, party, inventory, purse, dice and the game's status."""
    game = await uow.games.get(game_id)
    if game is None:  # pragma: no cover - the caller holds the game
        raise FightError(NO_FIGHT)
    hero = await uow.party.hero(game_id)
    result = engine.result()  # rolls loot and coin: before the dice are kept
    settled = settle(result, hero_id=hero.id, permadeath=game.options.permadeath)
    for sheet in settled.sheets:
        await uow.party.save(game_id, sheet)
    for id in settled.removed:
        await uow.party.remove(game_id, id)
        entity = await uow.entities.get(game_id, id)
        if entity is not None:
            await uow.entities.put(entity.model_copy(update={"status": EntityStatus.GONE}))
    held = await uow.inventory.counts(game_id)
    after = Counter(result.inventory) + Counter(result.loot)
    for item in sorted(set(held) | set(after)):
        if delta := after[item] - held.get(item, 0):
            await uow.inventory.change(game_id, item, delta)
    state = await uow.games.get_state(game_id)
    await uow.games.save_state(
        state.model_copy(
            update={
                "pending_fight": None,
                "dice": engine.dice.snapshot(),
                "coins": state.coins + result.coins,
            }
        )
    )
    if settled.game_over:
        await uow.games.set_status(game_id, GameStatus.ENDED)
    return FightEnd(
        outcome=result.outcome,
        xp=result.xp,
        loot=result.loot,
        coins=result.coins,
        fallen=settled.fallen,
        level_ups=settled.level_ups,
        game_over=settled.game_over,
        foes=tuple(c.name for c in engine.state.combatants if c.side == "enemy"),
        log=tuple(e.text for e in engine.state.log[-LAST_LINES:]),
    )


async def _call_off(uow: UnitOfWork, game_id: UUID) -> None:
    """Drop a fight that no longer replays (a bug, or rules changed under it): nothing of it
    was kept yet, so the party, bag and dice are as they were before it began."""
    state = await uow.games.get_state(game_id)
    await uow.games.save_state(state.model_copy(update={"pending_fight": None}))


# --- the service -----------------------------------------------------------------------


class FightService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        *,
        tactician_for: TacticianFor | None = None,
        aftermath: Aftermath | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._tactician_for = tactician_for
        self._aftermath = aftermath

    async def tell(self, game_id: UUID, owner_id: UUID, end: FightEnd, sink: StorySink) -> None:
        """Narrate and record a fight that just ended (a plain summary if the model fails)."""
        if self._aftermath is not None:
            await self._aftermath(game_id, owner_id, end, sink)

    async def start(self, uow: UnitOfWork, game_id: UUID, fight: PendingFight) -> FightStep:
        """Store a new fight inside the caller's (locked) unit of work; foes who are quicker
        than the party move at once."""
        game = await uow.games.get(game_id)
        if game is None:
            raise FightError(NO_FIGHT)
        engine, actor = rebuild(fight, await uow.content.registry(game_id))
        return await self._play_on(uow, game.owner_id, game_id, engine, actor, fight)

    async def view(self, game_id: UUID, owner_id: UUID) -> ScreenState | None:
        async with self._uow_factory() as uow:
            await owned_game(uow, game_id, owner_id)
            fight = pending_of((await uow.games.get_state(game_id)).pending_fight)
            if fight is None:
                return None
            try:
                engine, actor = rebuild(fight, await uow.content.registry(game_id))
            except FightReplayError:
                log.exception(
                    "a stored fight no longer replays in game %s; calling it off", game_id
                )
                broken = fight
            else:
                return screen(engine, actor, fight)
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            if pending_of((await uow.games.get_state(game_id)).pending_fight) == broken:
                await _call_off(uow, game_id)
                await uow.commit()
        return None

    async def act(
        self,
        game_id: UUID,
        owner_id: UUID,
        choice: int,
        step: int,
        sink: StorySink | None = None,
    ) -> FightStep:
        """Play the party's choice and the foes' turns after it. Once committed, the screen
        goes to `sink`; a fight that ended is then told there."""
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await owned_game(uow, game_id, owner_id)
            if game.status == GameStatus.ENDED:
                raise FightError(STORY_ENDED)
            fight = pending_of((await uow.games.get_state(game_id)).pending_fight)
            if fight is None:
                raise FightError(NO_FIGHT)
            if step != len(fight.moves):
                raise FightError(OUT_OF_DATE)
            try:
                engine, actor = rebuild(fight, await uow.content.registry(game_id))
            except FightReplayError:
                log.exception(
                    "a stored fight no longer replays in game %s; calling it off", game_id
                )
                await _call_off(uow, game_id)
                await uow.commit()
                raise FightError(CALLED_OFF) from None
            if actor is None or actor.side != "party":
                raise FightError(NOT_YOUR_TURN)
            legal = engine.legal_actions(actor)
            if not 0 <= choice < len(legal):
                raise FightError(NOT_A_CHOICE)
            fight = fight.model_copy(update={"seen": len(engine.state.log)})
            engine.act(actor, legal[choice])
            fight = fight.model_copy(
                update={"moves": (*fight.moves, Move.of(actor.id, legal[choice]))}
            )
            played = await self._play_on(uow, owner_id, game_id, engine, engine.next_turn(), fight)
            await uow.commit()
        sink = sink or _NoSink()
        await sink.send(played.screen)
        if played.loot is not None:
            await sink.send(played.loot)
        if played.ended is not None:
            await self.tell(game_id, owner_id, played.ended, sink)
        return played

    async def _play_on(  # noqa: PLR0913, PLR0917 - one step of a fight, and whose it is
        self,
        uow: UnitOfWork,
        owner_id: UUID,
        game_id: UUID,
        engine: CombatEngine,
        actor: Combatant | None,
        fight: PendingFight,
    ) -> FightStep:
        """Enemies move until it's the party's turn or the fight is over; then store it."""
        moves = list(fight.moves)
        game = await uow.games.get(game_id)  # read once: the tactician's models, the loot's coin
        tactician = self._tactician_for(owner_id, game) if self._tactician_for and game else None
        while actor is not None and actor.side == "enemy":
            moves.append(await self._enemy_move(engine, actor, fight, tactician))
            actor = engine.next_turn()
        fight = fight.model_copy(update={"moves": tuple(moves)})
        view = screen(engine, actor, fight)
        if engine.is_over:
            end = await _finish(uow, game_id, engine)
            registry = await uow.content.registry(game_id)
            loot = fight_loot(end, registry, game.currency if game else "")
            shown = ScreenState(screen="loot", view=loot) if loot else None
            return FightStep(view, end, shown)
        state = await uow.games.get_state(game_id)
        await uow.games.save_state(
            state.model_copy(update={"pending_fight": fight.model_dump(mode="json")})
        )
        return FightStep(view, None)

    @staticmethod
    async def _enemy_move(
        engine: CombatEngine, actor: Combatant, fight: PendingFight, tactician: Tactician | None
    ) -> Move:
        legal = engine.legal_actions(actor)
        if actor.id in fight.bosses and tactician is not None:
            try:
                index, line = await tactician(engine, actor, legal)
                if 0 <= index < len(legal):
                    action, say = legal[index], " ".join(line.split())[:MAX_LINE]
                    if say:
                        _say(engine, actor, say)
                    engine.act(actor, action)
                    return Move.of(actor.id, action, "tactician", say)
                log.warning("the tactician picked %d of %d; the policy plays", index, len(legal))
            except Exception:
                log.warning("the tactician failed; the policy plays %s", actor.id)
        action = choose_action(engine, actor)
        engine.act(actor, action)
        return Move.of(actor.id, action, "policy")
