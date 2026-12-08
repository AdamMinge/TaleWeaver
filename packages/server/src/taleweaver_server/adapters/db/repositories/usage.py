"""SQL repositories: What every model call cost."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from taleweaver_server.domain.llm import LLMUsage
from taleweaver_server.domain.models import (
    UsageRecord,
)

from ..tables import (
    usage,
)


class SqlUsage:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, record: UsageRecord) -> None:
        u = record.usage
        await self.conn.execute(
            insert(usage).values(
                id=record.id,
                user_id=record.user_id,
                game_id=record.game_id,
                role=record.role,
                provider=record.provider,
                model=record.model,
                input_tokens=u.input_tokens,
                output_tokens=u.output_tokens,
                cache_read_tokens=u.cache_read_tokens,
                cache_write_tokens=u.cache_write_tokens,
                cost_usd=record.cost_usd,
                created_at=record.created_at,
            )
        )

    async def _sum(self, *where: Any) -> Decimal:
        query = select(func.coalesce(func.sum(usage.c.cost_usd), 0)).where(*where)
        return Decimal((await self.conn.execute(query)).scalar_one())

    async def spent(self, user_id: UUID, since: datetime) -> Decimal:
        return await self._sum(usage.c.user_id == user_id, usage.c.created_at >= since)

    async def spent_all(self, since: datetime) -> Decimal:
        return await self._sum(usage.c.created_at >= since)

    async def spent_by_user(self, user_ids: Sequence[UUID], since: datetime) -> dict[UUID, Decimal]:
        if not user_ids:
            return {}
        query = (
            select(usage.c.user_id, func.sum(usage.c.cost_usd))
            .where(usage.c.user_id.in_(user_ids), usage.c.created_at >= since)
            .group_by(usage.c.user_id)
        )
        return {r[0]: Decimal(r[1]) for r in await self.conn.execute(query)}

    async def daily(self, since: datetime, user_id: UUID | None = None) -> dict[date, Decimal]:
        day = func.date(func.timezone("UTC", usage.c.created_at))
        query = select(day, func.sum(usage.c.cost_usd)).where(usage.c.created_at >= since)
        if user_id is not None:
            query = query.where(usage.c.user_id == user_id)
        rows = await self.conn.execute(query.group_by(day).order_by(day))
        return {r[0]: Decimal(r[1]) for r in rows}

    async def top_users(self, since: datetime, limit: int) -> list[tuple[UUID, Decimal]]:
        total = func.sum(usage.c.cost_usd)
        query = (
            select(usage.c.user_id, total)
            .where(usage.c.created_at >= since)
            .group_by(usage.c.user_id)
            .order_by(total.desc(), usage.c.user_id)
            .limit(limit)
        )
        return [(r[0], Decimal(r[1])) for r in await self.conn.execute(query)]

    async def records(self, game_id: UUID, since: datetime) -> list[UsageRecord]:
        query = (
            select(usage)
            .where(usage.c.game_id == game_id, usage.c.created_at >= since)
            .order_by(usage.c.created_at)
        )
        found = []
        for r in await self.conn.execute(query):
            d = r._asdict()
            tokens = LLMUsage(
                d.pop("input_tokens"),
                d.pop("output_tokens"),
                d.pop("cache_read_tokens"),
                d.pop("cache_write_tokens"),
            )
            found.append(UsageRecord(**d, usage=tokens))
        return found

    async def for_game(self, game_id: UUID) -> Decimal:
        return await self._sum(usage.c.game_id == game_id)
