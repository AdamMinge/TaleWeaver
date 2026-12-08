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
from taleweaver_engine.checks import Outcome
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
    timeline,
)
from taleweaver_engine.content import Creature, Item
from taleweaver_engine.dice import Dice
from taleweaver_engine.encounter import Rating, rate
from taleweaver_engine.progression import add_xp
from taleweaver_engine.registry import Registry
from taleweaver_protocol import (
    LootItem,
    LootView,
    RollView,
    ScreenState,
    ServerMessage,
)

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import Game, GameStatus
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import EntityStatus

from . import fight_approach
from .fight_view import screen
from .games import owned_game
from .pictures.paths import game_picture
from .views import item_rows

log = logging.getLogger(__name__)

LAST_LINES = 10  # of the fight's log, for the aftermath
MAX_LINE = 120  # a boss's shouted line, at most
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
    opened: bool = True  # False: the party hasn't yet chosen how to meet it (fight_approach)
    approach: tuple[str, ...] = ()  # how they met it: lines the log opens with
    ambushed: bool = False  # a failed try: the foes strike first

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
    opened: bool = True,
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
        opened=opened,
    )


RATING_RUNS = 40  # simulated fights behind a rating
RATING_SEEDS = 1_000_000  # the rating's seed is drawn from 1..this


def fight_rating(fight: PendingFight, registry: Registry, seed: int) -> Rating:
    """How dangerous the fight looks: the same simulation for the GM's fights and test mode's."""
    return rate(fight.party, fight.foes, registry, fight.inventory, seed=seed, runs=RATING_RUNS)


def rated(fight: PendingFight, registry: Registry, seed: int) -> PendingFight:
    return fight.model_copy(update={"rating": str(fight_rating(fight, registry, seed))})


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
    for line in fight.approach:
        engine.state.emit("approach", line)
    if fight.ambushed:  # the foes act before anyone in the party
        for c in engine.state.combatants:
            if c.side == "party":
                timeline.push_back(c, timeline.STANDARD_DELAY, 0)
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
    outcome: Literal["victory", "defeat", "fled", "avoided"]
    xp: int
    loot: tuple[str, ...]  # item ids, one per item
    coins: int
    fallen: tuple[str, ...]
    level_ups: tuple[str, ...]
    game_over: bool
    foes: tuple[str, ...] = ()  # names, as the fight showed them
    log: tuple[str, ...] = ()  # the fight's last lines
    roll: RollView | None = None  # an avoided fight: the try that avoided it


Aftermath = Callable[[UUID, UUID, FightEnd, StorySink], Awaitable[None]]
"""Tell and record how a fight ended (game, owner, end, sink); it never raises."""


@dataclass(frozen=True)
class FightStep:
    screen: ScreenState
    ended: FightEnd | None
    loot: ScreenState | None = None  # after a win with something to show


def fight_loot(end: FightEnd, registry: Registry, currency: str, game_id: UUID) -> LootView | None:
    """What a won fight dropped, for the loot screen; None when there's nothing to show."""
    if end.outcome != "victory" or not (end.loot or end.coins):
        return None
    items = []
    for item_id, count in Counter(end.loot).items():  # in the order they dropped
        item = registry.find(Item, item_id)
        name, rows = (item.name, item_rows(item, registry)) if item else (item_id, [])
        picture = game_picture(game_id, "item", item_id)
        items.append(LootItem(name=name, count=count, rows=rows, picture=picture))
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


APPROACH_STEP = -1  # a fight not yet started shows this step


async def _keep(uow: UnitOfWork, game_id: UUID, fight: PendingFight) -> None:
    state = await uow.games.get_state(game_id)
    await uow.games.save_state(
        state.model_copy(update={"pending_fight": fight.model_dump(mode="json")})
    )


async def _avoid(
    uow: UnitOfWork,
    game_id: UUID,
    fight: PendingFight,
    tried: "fight_approach.Tried",
    registry: Registry,
) -> FightStep:
    """The party got past without a blow: the fight is gone, and nothing else changed."""
    state = await uow.games.get_state(game_id)
    await uow.games.save_state(state.model_copy(update={"pending_fight": None}))
    engine, _ = rebuild(fight, registry)
    foes = tuple(c.name for c in engine.state.combatants if c.side == "enemy")
    view = screen(engine, None, fight, game_id).view
    shown = view.model_copy(
        update={"outcome": "avoided", "log": [tried.line], "choices": [], "approach": False}
    )
    end = FightEnd(
        outcome="avoided",
        xp=0,
        loot=(),
        coins=0,
        fallen=(),
        level_ups=(),
        game_over=False,
        foes=foes,
        log=(tried.line,),
        roll=tried.roll,
    )
    return FightStep(ScreenState(screen="fight", view=shown), end)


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
        if not fight.opened:  # nothing moves until the party chooses how to meet it
            await _keep(uow, game_id, fight)
            return FightStep(screen(engine, actor, fight, game_id), None)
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
                return screen(engine, actor, fight, game_id)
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
            if not fight.opened:
                played = await self._approach(uow, owner_id, game_id, fight, choice, step)
                await uow.commit()
                return await self._show(game_id, owner_id, played, sink)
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
        return await self._show(game_id, owner_id, played, sink)

    async def _show(
        self, game_id: UUID, owner_id: UUID, played: FightStep, sink: StorySink | None
    ) -> FightStep:
        """Send a committed step to `sink`: the screen, the loot, and a fight that ended."""
        sink = sink or _NoSink()
        await sink.send(played.screen)
        if played.loot is not None:
            await sink.send(played.loot)
        if played.ended is not None:
            await self.tell(game_id, owner_id, played.ended, sink)
        return played

    async def _approach(  # noqa: PLR0913, PLR0917 - the fight, and the party's choice
        self,
        uow: UnitOfWork,
        owner_id: UUID,
        game_id: UUID,
        fight: PendingFight,
        choice: int,
        step: int,
    ) -> FightStep:
        """The party meets the fight: head on, or by a try that may avoid it."""
        if step != APPROACH_STEP:
            raise FightError(OUT_OF_DATE)
        registry = await uow.content.registry(game_id)
        found = fight_approach.options(fight, registry)
        if not 0 <= choice < len(found):
            raise FightError(NOT_A_CHOICE)
        kind = found[choice][0]
        update: dict[str, object] = {"opened": True}
        if kind != "fight":
            tried = fight_approach.attempt(fight, kind, registry)
            if tried.outcome in (Outcome.SUCCESS, Outcome.CRITICAL):
                return await _avoid(uow, game_id, fight, tried, registry)
            after = fight_approach.AFTER[tried.outcome]
            update |= {"approach": (tried.line, after), "ambushed": tried.outcome == Outcome.FAIL}
        fight = fight.model_copy(update=update)
        engine, actor = rebuild(fight, registry)
        return await self._play_on(uow, owner_id, game_id, engine, actor, fight)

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
        view = screen(engine, actor, fight, game_id)
        if engine.is_over:
            end = await _finish(uow, game_id, engine)
            registry = await uow.content.registry(game_id)
            loot = fight_loot(end, registry, game.currency if game else "", game_id)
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
