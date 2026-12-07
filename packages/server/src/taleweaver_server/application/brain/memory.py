"""Memory work done in the background: the memory keeper's passes, and embedding memory
docs for search."""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict

from taleweaver_server.domain.llm import ChatMessage, LLMError, Prompt, SystemBlock
from taleweaver_server.domain.memory import Fact, Job, MemoryDoc
from taleweaver_server.domain.models import Game
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.ports import Clock, Embedder, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import ENTITY_ID, Entity, EntityKind

from ..jobs import Postpone
from ..metering import SpendLimitError, day_start
from ..pictures.making import PictureQueue
from .access import ModelAccess
from .prompts import memory_instructions
from .roles import MEMORY

log = logging.getLogger(__name__)

EMBED_BATCH = 64


class EmbedDocs:
    """Give every memory doc without a vector its embedding."""

    def __init__(
        self, uow_factory: UnitOfWorkFactory, embedder: Embedder, *, batch: int = EMBED_BATCH
    ) -> None:
        self._uow_factory, self._embedder, self._batch = uow_factory, embedder, batch

    async def execute(self, batch: int | None = None) -> int:
        """Embed one batch; how many docs it embedded."""
        size = batch or self._batch
        async with self._uow_factory() as uow:
            docs = await uow.memory.unembedded(size)
        if not docs:
            return 0
        vectors = await self._embedder.embed([d.text for d in docs])
        async with self._uow_factory() as uow:
            for doc, vector in zip(docs, vectors, strict=True):
                await uow.memory.set_embedding(doc.id, vector)
            await uow.commit()
        return len(docs)

    async def handle(self, job: Job) -> None:
        """The `embed` job: drain every pending doc (a running job can't re-queue itself)."""
        while await self.execute() == self._batch:
            pass


# --- the memory keeper ------------------------------------------------------------------

MEMORY_WINDOW = 8  # unread turns that call for a pass (the default; see LiveSettings)
MEMORY_BATCH = 5  # turns one pass reads (the newest stay verbatim in the context)
BEHIND_AFTER = 3  # failed passes in a row before the player is told
IDLE_MINUTES = 20  # a game left this long gets its "Previously:" recap (the default)
MAX_TEXT = 500
MAX_SUMMARY = 1200  # a scene summary is cut here, never dropped
MAX_KEEPER_FACTS = 60  # the newest facts the keeper sees, about what its turns touch


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class NewFact(_Strict):
    subject: str  # an entity id, or ""
    text: str
    secret: bool


class Superseded(_Strict):
    fact_id: str
    text: str  # the corrected fact, or "" to retire it


class NewEntity(_Strict):
    id: str
    kind: Literal["person", "place", "faction", "thread"]
    name: str
    summary: str
    secret: bool


class EntityNote(_Strict):
    id: str
    summary: str


class MemoryReply(_Strict):
    facts: list[NewFact]
    superseded: list[Superseded]
    entities: list[NewEntity]
    notes: list[EntityNote]
    scene_summary: str


def _tomorrow(now: datetime) -> datetime:
    return day_start(now) + timedelta(days=1)


def _text(value: str) -> str | None:
    """Usable memory text: non-empty and not too long; None otherwise."""
    text = value.strip()
    return text if 0 < len(text) <= MAX_TEXT else None


@dataclass(frozen=True)
class _Batch:
    game: Game
    first: int
    last: int
    turns: list[TurnRecord]
    entities: dict[str, Entity]
    party: dict[str, str]  # id -> name: valid fact subjects too
    facts: list[Fact]


class MemoryPass:
    """Read the oldest unread turns once the window is full, and write them down: facts,
    new entities, notes and a scene summary. The model is asked without the game lock;
    the reply is applied under it, only if no other pass got there first."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        access: ModelAccess,
        clock: Clock,
        *,
        pictures: PictureQueue | None = None,
    ) -> None:
        self._uow_factory, self._access, self._clock = uow_factory, access, clock
        self._pictures = pictures

    async def handle(self, job: Job) -> None:
        if job.game_id is not None:
            await self.execute(job.game_id)

    async def execute(self, game_id: UUID) -> bool:
        batch = await self._read(game_id)
        if batch is None:
            return False
        try:
            await self._access.check(batch.game.owner_id)
        except SpendLimitError:
            raise Postpone(_tomorrow(self._clock())) from None
        llm = self._access.llm(batch.game.owner_id, game_id)
        try:
            reply = await llm.structured(
                MEMORY.call(self._access.models(batch.game)), self._prompt(batch), MemoryReply
            )
        except LLMError:
            await self._failed(game_id)
            raise
        return await self._apply(batch, reply.value)

    async def _read(self, game_id: UUID) -> _Batch | None:
        async with self._uow_factory() as uow:
            game = await uow.games.get(game_id)
            if game is None:
                return None
            state = await uow.games.get_state(game_id)
            first = state.memory_next
            if state.turn - first + 1 < self._access.live.snapshot.memory_window:
                return None
            last = min(first + MEMORY_BATCH - 1, state.turn)  # never past the last turn
            recent = await uow.turns.recent(game_id, state.turn - first + 1)
            turns = [t for t in recent if first <= t.number <= last]
            entities = {e.id: e for e in await uow.entities.list(game_id)}
            party = {s.id: s.name for s in await uow.party.members(game_id)}
            told = " ".join(
                f"{t.player_input} {t.narration} " + " ".join(r.summary for r in t.results)
                for t in turns
            ).lower()
            touched = {e.id for e in entities.values() if e.id in told or e.name.lower() in told}
            facts = await uow.memory.facts(game_id, subjects=touched | set(party))
            return _Batch(
                game=game,
                first=first,
                last=last,
                turns=turns,
                entities=entities,
                party=party,
                facts=facts[-MAX_KEEPER_FACTS:],
            )

    @staticmethod
    def _prompt(batch: _Batch) -> Prompt:
        def mark(secret: bool) -> str:
            return " [secret]" if secret else ""

        known = "\n".join(
            [f"- {id}: {name} (party)" for id, name in batch.party.items()]
            + [f"- {e.id}: {e.name} ({e.kind}){mark(e.secret)}" for e in batch.entities.values()]
        )
        facts = "\n".join(f"- {f.id}: {f.text}{mark(f.secret)}" for f in batch.facts)
        turns = "\n\n".join(
            f"### Turn {t.number}\n> {t.asked()}\n"
            + "".join(f"- {r.summary}\n" for r in t.results)
            + t.narration
            for t in batch.turns
        )
        message = (
            f"## Known people, places and leads\n{known or 'none'}\n\n"
            f"## Current facts\n{facts or 'none'}\n\n"
            f"## Turns {batch.first} to {batch.last}\n{turns}\n\n"
            "Write the memory for these turns."
        )
        setting = f"# The game: {batch.game.title}\n\n{batch.game.setting}"
        return Prompt(
            (SystemBlock(memory_instructions()), SystemBlock(setting, cache=True)),
            (ChatMessage("user", message),),
        )

    async def _failed(self, game_id: UUID) -> None:
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            state = await uow.games.get_state(game_id)
            failures = state.memory_failures + 1
            await uow.games.save_state(state.model_copy(update={"memory_failures": failures}))
            await uow.commit()

    async def _apply(self, batch: _Batch, reply: MemoryReply) -> bool:
        game_id, now = batch.game.id, self._clock()
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            state = await uow.games.get_state(game_id)
            if state.memory_next != batch.first:  # another pass got there first
                return False
            entities = {e.id: e for e in await uow.entities.list(game_id)}
            before = dict(entities)
            facts = {f.id: f for f in await uow.memory.facts(game_id)}
            writer = _Writer(uow, game_id, batch.last, entities, facts, set(batch.party))
            for item in reply.entities:
                await writer.entity(item)
            for note in reply.notes:
                await writer.note(note)
            for fact in reply.facts:
                await writer.fact(fact)
            for old in reply.superseded:
                await writer.supersede(old)
            if self._pictures is not None:
                for id, entity in writer.entities.items():
                    await self._pictures.shown(uow, before.get(id), entity)
            summary = reply.scene_summary.strip()[:MAX_SUMMARY]
            if summary:
                await uow.memory.add_summary(
                    MemoryDoc(
                        id=uuid4(),
                        game_id=game_id,
                        kind="summary",
                        fact_id=None,
                        text=summary,
                        secret=names_a_secret(summary, writer.entities.values()),
                        turn_from=batch.first,
                        turn_to=batch.last,
                        created_at=now,
                    )
                )
            update = {"memory_next": batch.last + 1, "memory_failures": 0}
            await uow.games.save_state(state.model_copy(update=update))
            await uow.jobs.enqueue("embed", None, "embed", {}, now)
            await uow.commit()
        return True


def names_a_secret(text: str, entities: Iterable[Entity]) -> bool:
    """A summary that names a secret entity is kept secret, whatever the keeper was told."""
    lowered = text.lower()
    return any(e.secret and (e.name.lower() in lowered or e.id in lowered) for e in entities)


class _Writer:
    """Applies a keeper reply item by item; a bad item is dropped (and logged), never the
    whole reply."""

    def __init__(  # noqa: PLR0913, PLR0917 - one reply's whole context
        self,
        uow: UnitOfWork,
        game_id: UUID,
        turn: int,
        entities: dict[str, Entity],
        facts: dict[UUID, Fact],
        party: set[str],
    ) -> None:
        self.uow, self.game_id, self.turn = uow, game_id, turn
        self.entities, self.facts, self.party = entities, facts, party

    @staticmethod
    def _drop(kind: str, reason: str) -> None:
        log.info("memory pass dropped a %s: %s", kind, reason)

    async def entity(self, item: NewEntity) -> None:
        name = _text(item.name)
        if not re.fullmatch(ENTITY_ID, item.id) or item.id in self.entities or name is None:
            self._drop("new entity", "bad or taken id, or no name")
            return
        entity = Entity(
            game_id=self.game_id,
            id=item.id,
            kind=EntityKind(item.kind),
            name=name,
            summary=item.summary.strip()[:MAX_TEXT],
            secret=item.secret,
            created_turn=self.turn,
            updated_turn=self.turn,
        )
        self.entities[entity.id] = entity
        await self.uow.entities.put(entity)

    async def note(self, note: EntityNote) -> None:
        entity, summary = self.entities.get(note.id), _text(note.summary)
        if entity is None or summary is None:
            self._drop("note", "unknown entity or empty summary")
            return
        changed = entity.model_copy(update={"summary": summary, "updated_turn": self.turn})
        self.entities[entity.id] = changed
        await self.uow.entities.put(changed)

    def _new_fact(self, subject: str | None, text: str, secret: bool) -> Fact:
        about = self.entities.get(subject or "")
        return Fact(
            id=uuid4(),
            game_id=self.game_id,
            subject_id=subject,
            text=text,
            secret=secret or (about is not None and about.secret),
            created_turn=self.turn,
        )

    async def fact(self, item: NewFact) -> None:
        text = _text(item.text)
        known = item.subject in self.entities or item.subject in self.party
        if text is None or (item.subject and not known):
            self._drop("fact", "empty text or unknown subject")
            return
        await self.uow.memory.add_fact(self._new_fact(item.subject or None, text, item.secret))

    async def supersede(self, item: Superseded) -> None:
        try:
            old = self.facts.get(UUID(item.fact_id))
        except ValueError:
            old = None
        if old is None:
            self._drop("superseded fact", "no such current fact")
            return
        text = _text(item.text)
        new = self._new_fact(old.subject_id, text, old.secret) if text else None
        if not await self.uow.memory.supersede(self.game_id, old.id, new):
            self._drop("superseded fact", "already superseded")
