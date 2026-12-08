"""SQL repositories: The audit log, the data browser and server settings."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import String, cast, delete, func, insert, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from taleweaver_server.domain.browse import BrowsePage, BrowseTable, cell
from taleweaver_server.domain.models import (
    AuditEntry,
)

from ..tables import (
    audit_log,
    metadata,
    server_settings,
)


class SqlAudit:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, entry: AuditEntry) -> None:
        await self.conn.execute(
            insert(audit_log).values(
                id=entry.id,
                at=entry.at,
                admin_id=entry.admin_id,
                action=entry.action,
                target=entry.target,
                detail=entry.detail,
            )
        )

    async def count(self) -> int:
        return int(
            (await self.conn.execute(select(func.count()).select_from(audit_log))).scalar_one()
        )

    async def recent(self, limit: int, offset: int) -> list[AuditEntry]:
        query = (
            select(audit_log)
            .order_by(audit_log.c.at.desc(), audit_log.c.id)
            .limit(limit)
            .offset(offset)
        )
        return [AuditEntry.model_validate(r._asdict()) for r in await self.conn.execute(query)]


class SqlBrowse:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    @staticmethod
    def _kept(table: BrowseTable, game_id: UUID | None, text: str) -> list[Any]:
        t = metadata.tables[table.name]
        where: list[Any] = []
        if game_id is not None and table.scope is not None:
            where.append(t.c[table.scope] == game_id)
        if wanted := text.strip().lower():  # any shown column, as text, in any case
            where.append(
                or_(
                    *(
                        func.lower(cast(t.c[c], String)).contains(wanted, autoescape=True)
                        for c in table.columns
                    )
                )
            )
        return where

    async def rows(  # noqa: PLR0913 - the table, its filters, the page and the order
        self,
        table: BrowseTable,
        game_id: UUID | None,
        limit: int,
        offset: int,
        *,
        text: str = "",
        oldest: bool = False,
    ) -> BrowsePage:
        t = metadata.tables[table.name]
        query = select(*(t.c[c] for c in table.columns)).where(*self._kept(table, game_id, text))
        query = query.order_by(*(t.c[c].asc() if oldest else t.c[c].desc() for c in table.order))
        query = query.limit(limit + 1).offset(offset)
        found = (await self.conn.execute(query)).all()
        rows = [[cell(v) for v in r] for r in found[:limit]]
        return BrowsePage(table.columns, rows, more=len(found) > limit)

    async def count(self, table: BrowseTable, game_id: UUID | None, *, text: str = "") -> int:
        t = metadata.tables[table.name]
        query = select(func.count()).select_from(t).where(*self._kept(table, game_id, text))
        return int((await self.conn.execute(query)).scalar_one())


class SqlSettings:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def all(self) -> dict[str, Any]:
        rows = await self.conn.execute(select(server_settings.c.key, server_settings.c.value))
        return {r.key: r.value for r in rows}

    async def put(self, key: str, value: Any, at: datetime, by: UUID | None) -> None:
        values = {"value": value, "updated_at": at, "updated_by": by}
        await self.conn.execute(
            pg_insert(server_settings)
            .values(key=key, **values)
            .on_conflict_do_update(index_elements=[server_settings.c.key], set_=values)
        )

    async def delete(self, key: str) -> None:
        await self.conn.execute(delete(server_settings).where(server_settings.c.key == key))
