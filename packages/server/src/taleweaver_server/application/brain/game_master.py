"""The coordinator: Decide → Resolve → Narrate → Record, for the opening, each
turn, and `/retry`.

A whole turn runs in one unit of work under the game lock: if anything fails before the
commit, nothing it did is kept (the spend is: `MeteredLLM` records it on its own). Live
narration and the committed blocks go to a `TurnSink`, which never fails the turn.
"""

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from taleweaver_engine.checks import Outcome
from taleweaver_protocol import Notice, ServerMessage, TurnDone

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.llm import ChatMessage, LLMClient, Prompt
from taleweaver_server.domain.memory import MemoryDoc
from taleweaver_server.domain.models import Game, NewBlock, StoredBlock
from taleweaver_server.domain.plan import OpResult, TurnPlan, TurnRecord
from taleweaver_server.domain.ports import Clock, Embedder, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import SecretNames

from ..fight import FightService, FightStep
from ..games import closed_why, owned_game
from ..pictures.making import PictureQueue
from ..views import story_block
from .access import ModelAccess
from .context import RECENT_TURNS, ContextBuilder, Remembered
from .lookups import MemorySearch, lookup_tools
from .memory import BEHIND_AFTER
from .narration import LiveFilter, name_speakers, parse_narration
from .prompts import (
    decide_instructions,
    fate_asked,
    narrate_instructions,
    opening_instructions,
    player_action,
)
from .resolve import MAX_PARTY, Resolution, resolve
from .roles import DECIDE, NARRATE, OPENING, Role
from .state import TurnState

log = logging.getLogger(__name__)

QUERY_EMBED_SECONDS = 2.0
SEARCH_LIMIT = 8  # memory docs a turn (or a recall) brings back
SUMMARIES = 3  # recent scene summaries in every turn's context
NOTHING_TO_RETELL = "There's nothing to retell yet."
RETOLD = "Retold:"
IN_A_FIGHT = "You're in a fight — choose what to do on the fight screen."
NO_RETELLING_FIGHTS = "A fight's aftermath can't be retold."
BEGIN = "## Begin\nOpen the game: set the first scene for the hero."
BEHIND_TEXT = "The game master's memory is falling behind — older events may be forgotten for now."
LAST_ROUND = "Plan what happens next, knowing these results. This is the last planning round."


class TurnSink(Protocol):
    """Where a turn's output goes. Delivery may fail (a closed socket); the turn goes on."""

    async def chunk(self, text: str) -> None: ...
    async def send(self, message: ServerMessage) -> None: ...


class _SafeSink:
    def __init__(self, inner: TurnSink) -> None:
        self._inner = inner

    async def chunk(self, text: str) -> None:
        try:
            await self._inner.chunk(text)
        except Exception:
            log.debug("live narration not delivered")

    async def send(self, message: ServerMessage) -> None:
        try:
            await self._inner.send(message)
        except Exception:
            log.debug("a %s message was not delivered", message.type)


@dataclass(frozen=True)
class _Played:
    stored: list[StoredBlock]
    suggestions: list[str]
    memory_behind: bool = False
    fight: FightStep | None = None  # the fight this turn started


@dataclass(frozen=True)
class _Turn:
    """What every step of one turn shares."""

    llm: LLMClient
    game: Game
    sink: TurnSink
    recent: Sequence[TurnRecord]  # the turns before this one
    role: Role = DECIDE
    instructions: str = ""
    memory: Remembered = field(default_factory=Remembered)
    search: MemorySearch | None = None  # the GM's `recall`


@dataclass(frozen=True)
class _Round:
    plan: TurnPlan
    resolution: Resolution
    after: TurnState


def _results(results: Sequence[OpResult]) -> str:
    return "\n".join(f"- {r.summary}" for r in results) or "- nothing changed"


NO_GM_IN_TEST = "No game master in test mode."
NO_LUCK = "You have no luck left. A night's rest brings a point back."
FATE_UNANSWERED = "The game master let that pass. Your luck is kept."


async def _gm_game(uow: UnitOfWork, game_id: UUID, owner_id: UUID) -> Game:
    """The owner's game, unless it's a test game: those never reach a model."""
    game = await owned_game(uow, game_id, owner_id)
    if game.options.sandbox:
        raise DomainError(NO_GM_IN_TEST)
    return game


class GameMaster:
    def __init__(  # noqa: PLR0913 - the coordinator's collaborators
        self,
        uow_factory: UnitOfWorkFactory,
        access: ModelAccess,
        clock: Clock,
        *,
        builder: ContextBuilder | None = None,
        embedder: Embedder | None = None,
        fights: FightService | None = None,
        pictures: PictureQueue | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._access = access
        self._clock = clock
        self._builder = builder or ContextBuilder()
        self._embedder = embedder
        self._fights = fights or FightService(uow_factory, clock)
        self._pictures = pictures

    @staticmethod
    def _safe(sink: TurnSink) -> TurnSink:
        return _SafeSink(sink)

    # --- the three entry points ---------------------------------------------------

    async def opening(self, game_id: UUID, owner_id: UUID, sink: TurnSink) -> bool:
        """Open a game that has no turn yet; False when it already began."""
        sink, llm = self._safe(sink), self._access.llm(owner_id, game_id)
        async with self._uow_factory() as uow:  # most games began long ago: don't wait for
            await _gm_game(uow, game_id, owner_id)  # the lock (and a pooled connection)
            if await uow.turns.last(game_id) is not None:  # to find that out
                return False
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await _gm_game(uow, game_id, owner_id)
            if await uow.turns.last(game_id) is not None:  # opened meanwhile
                return False
            await self._access.check(owner_id)
            played = await self._play(uow, game, llm, sink, None)
            await uow.commit()
        await self._deliver(sink, played.stored, played.suggestions)
        return True

    async def take_turn(
        self, game_id: UUID, owner_id: UUID, text: str, sink: TurnSink, *, fate: bool = False
    ) -> None:
        """Play the player's action; with `fate`, `text` is what they spend luck to make true."""
        await self._access.check(owner_id)
        sink, llm = self._safe(sink), self._access.llm(owner_id, game_id)
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await _gm_game(uow, game_id, owner_id)
            state = await uow.games.get_state(game_id)
            if reason := closed_why(game, state, in_a_fight=IN_A_FIGHT):
                raise DomainError(reason)
            if fate and state.luck <= 0:
                raise DomainError(NO_LUCK)
            stored: list[StoredBlock] = []
            if await uow.turns.last(game_id) is None:  # the opening never ran: run it first
                stored += (await self._play(uow, game, llm, sink, None)).stored
            played = await self._play(uow, game, llm, sink, text, fate=fate)
            await uow.commit()
        await self._deliver(sink, stored + played.stored, played.suggestions)
        if played.memory_behind:
            await sink.send(Notice(text=BEHIND_TEXT))
        if played.fight is not None:  # the turn started a fight: its screen comes next
            await sink.send(played.fight.screen)
            if played.fight.loot is not None:
                await sink.send(played.fight.loot)
            if played.fight.ended is not None:  # over before the party could choose
                await self._fights.tell(game_id, owner_id, played.fight.ended, sink)

    async def retell(self, game_id: UUID, owner_id: UUID, sink: TurnSink) -> None:
        """Narrate the last turn again: the same outcomes in new words."""
        await self._access.check(owner_id)
        sink, llm = self._safe(sink), self._access.llm(owner_id, game_id)
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await _gm_game(uow, game_id, owner_id)
            state = await uow.games.get_state(game_id)
            if reason := closed_why(game, state):
                raise DomainError(reason)
            last = await uow.turns.last(game_id)
            if last is None:
                raise DomainError(NOTHING_TO_RETELL)
            if last.kind == "fight":
                raise DomainError(NO_RETELLING_FIGHTS)
            world = await TurnState.load(uow, game_id, last.number)
            earlier = (await uow.turns.recent(game_id, RECENT_TURNS + 1))[:-1]
            memory, search = await self._remember(uow, world, last.player_input)
            turn = _Turn(llm, game, sink, earlier, memory=memory, search=search)
            narration = await self._narrate(
                turn, world, last.player_input or None, last.plans, last.results
            )
            blocks, suggestions = parse_narration(narration)
            blocks = name_speakers(blocks, world.party.values(), world.entities.values())
            stored = await uow.story.append(
                game_id, last.number, [NewBlock(kind="system", text=RETOLD), *blocks], self._clock()
            )
            await uow.turns.set_narration(game_id, last.number, narration)
            await uow.commit()
        await self._deliver(sink, stored, suggestions)

    # --- one turn -------------------------------------------------------------------

    async def _play(  # noqa: PLR0913 - one turn, and whether it spends luck on fate
        self,
        uow: UnitOfWork,
        game: Game,
        llm: LLMClient,
        sink: TurnSink,
        text: str | None,
        *,
        fate: bool = False,
    ) -> _Played:
        """Plan, resolve, narrate and stage one turn (the opening when `text` is None)."""
        opening = text is None
        state = await uow.games.get_state(game.id)
        number = 0 if opening else state.turn + 1
        original = await TurnState.load(uow, game.id, number)
        original.fate = (text or "") if fate else ""
        recent = await uow.turns.recent(game.id, RECENT_TURNS)
        memory, search = await self._remember(uow, original, text or "")
        turn = (
            _Turn(llm, game, sink, recent, OPENING, opening_instructions(game.options))
            if opening
            else _Turn(llm, game, sink, recent, DECIDE, decide_instructions(game.options))
        )
        turn = replace(turn, memory=memory, search=search)
        if opening:
            ask = BEGIN
        elif fate:
            ask = fate_asked(text or "")
        else:
            ask = f"## The player's action\n{player_action(text or '')}"
        first = await self._round(turn, original, ask, round=1, outcomes={})
        rounds = [first]
        if first.plan.follow_up and not opening:
            again = (
                f"{ask}\n\n## Results so far\n{_results(first.resolution.results)}\n\n{LAST_ROUND}"
            )
            last = await self._round(
                turn, first.after, again, round=2, outcomes=first.resolution.outcomes
            )
            rounds.append(last)
        work = rounds[-1].after
        plans = tuple(r.plan for r in rounds)
        results = tuple(x for r in rounds for x in r.resolution.results)
        narration = await self._narrate(turn, work, text, plans, results)
        blocks, suggestions = parse_narration(narration)
        blocks = name_speakers(blocks, work.party.values(), work.entities.values())
        said = f"\u2726 Fate: {text}" if fate else text
        new = [NewBlock(kind="player", text=said)] if said is not None else []
        new += [line for r in rounds for line in r.resolution.lines]
        if fate and not work.fate_answer:  # the GM let it pass: nothing was spent
            new.append(NewBlock(kind="system", text=FATE_UNANSWERED))
        new += blocks
        now = self._clock()
        stored = await uow.story.append(game.id, number, new, now)
        await uow.turns.add(
            TurnRecord(
                game_id=game.id,
                number=number,
                kind="opening" if opening else "action",
                player_input=f"Fate: {text}" if fate else text or "",
                plans=plans,
                results=results,
                narration=narration,
                created_at=now,
            )
        )
        await self._record(uow, work, original, self._pictures)
        fight = None
        if work.fight is not None:  # it starts from the party, bag and dice the turn left
            setup = work.fight.model_copy(
                update={
                    "party": tuple(work.party.values()),
                    "inventory": dict(work.inventory),
                    "dice": work.dice.snapshot(),
                }
            )
            fight = await self._fights.start(uow, game.id, setup)
        before, settings = original.state, self._access.live.snapshot
        if number - before.memory_next + 1 >= settings.memory_window:  # dedupes while pending
            await uow.jobs.enqueue("memory_pass", game.id, "pass", {}, now)
        idle = now + timedelta(minutes=settings.idle_minutes)  # each turn pushes the recap back
        await uow.jobs.enqueue("recap", game.id, "recap", {}, idle, reschedule=True)
        await uow.games.touch(game.id, now)
        return _Played(stored, suggestions, before.memory_failures >= BEHIND_AFTER, fight)

    async def _round(
        self,
        turn: _Turn,
        work: TurnState,
        ask: str,
        *,
        round: int,
        outcomes: Mapping[str, Outcome],
    ) -> _Round:
        """Plan, resolve on a copy, and repair once if any operation can't happen."""
        message = f"{self._builder.world(work, turn.recent, turn.memory)}\n\n{ask}"
        plan = await self._decide(turn, work, message)
        trial = work.copy()
        resolution = resolve(plan, trial, round, outcomes=outcomes)
        if resolution.errors:
            problems = "\n".join(f"- {e}" for e in resolution.errors)
            repair = (
                f"{message}\n\n## Your plan\n{plan.model_dump_json()}\n\n"
                f"## These operations can't happen\n{problems}\n\n"
                "Return the whole plan again, repaired: fix or remove them."
            )
            plan = await self._decide(turn, work, repair)
            trial = work.copy()
            resolution = resolve(plan, trial, round, outcomes=outcomes)
        return _Round(plan, resolution, trial)

    async def _decide(self, turn: _Turn, work: TurnState, message: str) -> TurnPlan:
        system = self._builder.system(turn.game, turn.instructions)
        prompt = Prompt(system, (ChatMessage("user", message),))
        call = turn.role.call(self._access.models(turn.game))
        tools = lookup_tools(work, turn.search)
        reply = await turn.llm.structured(call, prompt, TurnPlan, tools)
        return reply.value

    async def _narrate(
        self,
        turn: _Turn,
        world: TurnState,
        text: str | None,
        plans: Sequence[TurnPlan],
        results: Sequence[OpResult],
    ) -> str:
        decided = "\n".join(f"- {p.interpretation} (notes: {p.narration_notes})" for p in plans)
        asked = player_action(text) if text else "(the game begins: narrate the opening scene)"
        message = (
            f"{self._builder.world(world, turn.recent, turn.memory)}\n\n"
            f"## The player's action\n{asked}\n\n"
            f"## What was decided\n{decided}\n\n## What happened\n{_results(results)}\n\n"
            "Do not change these outcomes."
        )
        prompt = Prompt(
            self._builder.system(turn.game, narrate_instructions(turn.game.options)),
            (ChatMessage("user", message),),
        )
        secrets = SecretNames(world.entities.values())  # as they stand after this turn
        live = LiveFilter(secrets)

        async def on_text(chunk: str) -> None:
            shown = live.feed(chunk)
            if shown:
                await turn.sink.chunk(shown)

        streamed = await turn.llm.stream_text(
            NARRATE.call(self._access.models(turn.game)), prompt, on_text
        )
        rest = live.flush()
        if rest:
            await turn.sink.chunk(rest)
        return secrets.redact(streamed.text)

    async def _query_vector(self, text: str) -> list[float] | None:
        if self._embedder is None or not text.strip():
            return None
        try:  # a turn never waits long on the embedder (it may still be loading)
            return await asyncio.wait_for(self._embedder.embed_query(text), QUERY_EMBED_SECONDS)
        except Exception:  # memory still works on words alone
            log.warning("query embedding failed; searching memory by words only")
            return None

    async def _remember(
        self, uow: UnitOfWork, world: TurnState, text: str
    ) -> tuple[Remembered, MemorySearch]:
        """The summaries and facts this turn should see, and the GM's `recall`."""
        game_id = world.game.id
        place = world.entities.get(world.state.location_id or "")
        here = {e.id for e in world.entities.values() if place and e.place_id == place.id}
        subjects = here | set(world.party) | ({place.id} if place else set())
        about = await uow.memory.facts(game_id, subjects=subjects)
        query = text.strip()  # the place's own facts come in as subject facts already
        found = await uow.memory.search(
            game_id, query, await self._query_vector(query), limit=SEARCH_LIMIT, secrets=True
        )
        facts: dict[str, bool] = {doc.text: doc.secret for doc in found}  # ranked hits first
        for fact in reversed(about):  # then what's known about who and what is here, newest
            facts.setdefault(fact.text, fact.secret)
        summaries = await uow.memory.summaries(game_id, SUMMARIES)

        async def search(query: str) -> list[MemoryDoc]:
            vector = await self._query_vector(query)
            return await uow.memory.search(game_id, query, vector, limit=SEARCH_LIMIT, secrets=True)

        story = tuple(f"[secret] {d.text}" if d.secret else d.text for d in summaries)
        memory = Remembered(story, tuple(facts.items()))
        return memory, search

    @staticmethod
    async def _record(
        uow: UnitOfWork, work: TurnState, original: TurnState, pictures: PictureQueue | None
    ) -> None:
        changes = work.changes(original)
        game_id = work.game.id
        await uow.games.save_state(changes.state)
        for id in changes.left:
            await uow.party.remove(game_id, id)
        for sheet in changes.sheets:
            if sheet.id in changes.joined:  # positions grow turn by turn: joiners sort last
                position = work.number * MAX_PARTY + 1 + changes.joined.index(sheet.id)
                await uow.party.add(game_id, sheet, position=position, is_hero=False)
            else:
                await uow.party.save(game_id, sheet)
        for item_id, delta in changes.inventory.items():
            await uow.inventory.change(game_id, item_id, delta)
        for entity in changes.entities:
            await uow.entities.put(entity)
            if pictures is not None:
                await pictures.shown(uow, original.entities.get(entity.id), entity)

    @staticmethod
    async def _deliver(sink: TurnSink, stored: list[StoredBlock], suggestions: list[str]) -> None:
        for block in stored:
            await sink.send(story_block(block))
        await sink.send(TurnDone(suggestions=suggestions))
