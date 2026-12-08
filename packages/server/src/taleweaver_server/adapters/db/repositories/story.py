"""SQL repositories: The story, the world's entities, turns and the player's notes."""

from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import (
    NewBlock,
    Note,
    StoredBlock,
)
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus

from ..tables import (
    entities,
    notes,
    story_blocks,
    turns,
)


def _block_values(block: StoredBlock) -> dict[str, object]:
    """A block as a row: its roll as JSON, the rest as it is."""
    values = block.model_dump(exclude={"roll"})
    values["roll"] = block.roll.model_dump(mode="json") if block.roll else None
    return values


class SqlStory:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def last_seq(self, game_id: UUID) -> int:
        query = select(func.coalesce(func.max(story_blocks.c.seq), 0)).where(
            story_blocks.c.game_id == game_id
        )
        return int((await self.conn.execute(query)).scalar_one())

    async def append(
        self, game_id: UUID, turn: int, blocks: Sequence[NewBlock], at: datetime
    ) -> list[StoredBlock]:
        start = await self.last_seq(game_id)
        stored = [
            StoredBlock(
                game_id=game_id,
                seq=start + i,
                turn=turn,
                kind=b.kind,
                text=b.text,
                speaker=b.speaker,
                created_at=at,
                tone=b.tone,
                speaker_ref=b.speaker_ref,
                roll=b.roll,
            )
            for i, b in enumerate(blocks, 1)
        ]
        if stored:
            await self.conn.execute(insert(story_blocks), [_block_values(s) for s in stored])
        return stored

    async def after(self, game_id: UUID, after_seq: int, limit: int = 200) -> list[StoredBlock]:
        newest = (
            select(story_blocks)
            .where(story_blocks.c.game_id == game_id, story_blocks.c.seq > after_seq)
            .order_by(story_blocks.c.seq.desc())
            .limit(limit)
        )
        rows = (await self.conn.execute(newest)).all()
        return [StoredBlock.model_validate(r._asdict()) for r in reversed(rows)]

    async def page(self, game_id: UUID, limit: int, offset: int) -> list[StoredBlock]:
        query = (
            select(story_blocks)
            .where(story_blocks.c.game_id == game_id)
            .order_by(story_blocks.c.seq.desc())
            .limit(limit)
            .offset(offset)
        )
        return [StoredBlock.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def search(self, game_id: UUID, words: Sequence[str], limit: int) -> list[StoredBlock]:
        query = select(story_blocks).where(story_blocks.c.game_id == game_id)
        for word in words:
            literal = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query = query.where(story_blocks.c.text.ilike(f"%{literal}%", escape="\\"))
        query = query.order_by(story_blocks.c.seq.desc()).limit(limit)
        return [StoredBlock.model_validate(r._asdict()) for r in await self.conn.execute(query)]


def _entity_values(entity: Entity) -> dict[str, Any]:
    values = entity.model_dump(mode="json", exclude={"sheet"})
    values["game_id"] = entity.game_id
    values["sheet"] = entity.sheet.model_dump(mode="json") if entity.sheet else None
    return values


class SqlEntities:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def get(self, game_id: UUID, id: str) -> Entity | None:
        query = select(entities).where(entities.c.game_id == game_id, entities.c.id == id)
        row = (await self.conn.execute(query)).first()
        return Entity.model_validate(row._asdict()) if row else None

    async def put(self, entity: Entity) -> None:
        values = _entity_values(entity)
        upsert = pg_insert(entities).values(values)
        await self.conn.execute(
            upsert.on_conflict_do_update(
                index_elements=[entities.c.game_id, entities.c.id],
                set_={k: upsert.excluded[k] for k in values if k not in ("game_id", "id")},
            )
        )

    async def list(
        self,
        game_id: UUID,
        *,
        kinds: Collection[EntityKind] | None = None,
        status: EntityStatus | None = None,
    ) -> list[Entity]:
        query = select(entities).where(entities.c.game_id == game_id)
        if kinds is not None:
            query = query.where(entities.c.kind.in_([k.value for k in kinds]))
        if status is not None:
            query = query.where(entities.c.status == status.value)
        query = query.order_by(entities.c.created_turn, entities.c.id)
        return [Entity.model_validate(r._asdict()) for r in await self.conn.execute(query)]


def _turn_values(turn: TurnRecord) -> dict[str, Any]:
    values = turn.model_dump(mode="json")
    values["game_id"], values["created_at"] = turn.game_id, turn.created_at
    return values


class SqlTurns:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, turn: TurnRecord) -> None:
        await self.conn.execute(insert(turns).values(_turn_values(turn)))

    async def last(self, game_id: UUID) -> TurnRecord | None:
        found = await self.recent(game_id, 1)
        return found[0] if found else None

    async def recent(self, game_id: UUID, n: int) -> list[TurnRecord]:
        query = (
            select(turns).where(turns.c.game_id == game_id).order_by(turns.c.number.desc()).limit(n)
        )
        rows = (await self.conn.execute(query)).all()
        return [TurnRecord.model_validate(r._asdict()) for r in reversed(rows)]

    async def page(self, game_id: UUID, limit: int, offset: int) -> list[TurnRecord]:
        query = (
            select(turns)
            .where(turns.c.game_id == game_id)
            .order_by(turns.c.number.desc())
            .limit(limit)
            .offset(offset)
        )
        return [TurnRecord.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def set_narration(self, game_id: UUID, number: int, narration: str) -> None:
        result = await self.conn.execute(
            update(turns)
            .where(turns.c.game_id == game_id, turns.c.number == number)
            .values(narration=narration)
        )
        if result.rowcount == 0:
            raise NotFoundError("turn", number)


MAX_NOTE_NUMBER = 2**31 - 1


class SqlNotes:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, game_id: UUID, text: str, at: datetime) -> Note:
        highest = select(func.coalesce(func.max(notes.c.number), 0)).where(
            notes.c.game_id == game_id
        )
        number = int((await self.conn.execute(highest)).scalar_one()) + 1
        note = Note(game_id=game_id, number=number, text=text, created_at=at)
        await self.conn.execute(insert(notes).values(note.model_dump()))
        return note

    async def list(self, game_id: UUID) -> list[Note]:
        query = select(notes).where(notes.c.game_id == game_id).order_by(notes.c.number)
        return [Note.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def delete(self, game_id: UUID, number: int) -> bool:
        if not 0 < number <= MAX_NOTE_NUMBER:  # beyond the column's range: no such note
            return False
        result = await self.conn.execute(
            delete(notes).where(notes.c.game_id == game_id, notes.c.number == number)
        )
        return bool(result.rowcount)
