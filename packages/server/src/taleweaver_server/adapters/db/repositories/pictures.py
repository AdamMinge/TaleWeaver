"""Pictures: generated art and its record, keyed by what it shows."""

from typing import Any
from uuid import UUID

from sqlalchemy import Row, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from taleweaver_server.domain.pictures import (
    Picture,
    PictureData,
    PictureKind,
    check_one_owner,
)

from ..tables import pictures

_RECORD = [c for c in pictures.c if c.name != "data"]


def _picture(row: Row[Any]) -> Picture:
    return Picture.model_validate({c.name: getattr(row, c.name) for c in _RECORD})


class SqlPictures:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def get(self, key: str) -> PictureData | None:
        row = (await self.conn.execute(select(pictures).where(pictures.c.key == key))).first()
        return (_picture(row), row.data) if row else None

    async def info(self, key: str) -> Picture | None:
        row = (await self.conn.execute(select(*_RECORD).where(pictures.c.key == key))).first()
        return _picture(row) if row else None

    async def put(self, picture: Picture, data: bytes) -> None:
        check_one_owner(picture)
        values = {**picture.model_dump(), "data": data}
        stmt = pg_insert(pictures).values(**values)
        update = {k: stmt.excluded[k] for k in values if k != "key"}
        await self.conn.execute(stmt.on_conflict_do_update(index_elements=["key"], set_=update))

    async def for_pack(self, pack_id: str, kind: PictureKind | None) -> list[Picture]:
        query = select(*_RECORD).where(pictures.c.pack_id == pack_id)
        if kind is not None:
            query = query.where(pictures.c.kind == kind)
        return [_picture(r) for r in await self.conn.execute(query.order_by(pictures.c.key))]

    async def for_game(self, game_id: UUID) -> list[Picture]:
        query = select(*_RECORD).where(pictures.c.game_id == game_id).order_by(pictures.c.key)
        return [_picture(r) for r in await self.conn.execute(query)]
