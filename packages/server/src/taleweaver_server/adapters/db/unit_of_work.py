"""The SQL unit of work: one connection, one transaction, the repositories over it."""

from types import TracebackType
from typing import Self
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncTransaction

from taleweaver_server.domain.ports import UnitOfWorkFactory

from .repositories import (
    SqlAudit,
    SqlBrowse,
    SqlContent,
    SqlEntities,
    SqlGames,
    SqlInventory,
    SqlInvites,
    SqlJobs,
    SqlMemory,
    SqlNotes,
    SqlPacks,
    SqlParty,
    SqlPictures,
    SqlSettings,
    SqlStory,
    SqlTokens,
    SqlTurns,
    SqlUsage,
    SqlUsers,
)

_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))")


class SqlUnitOfWork:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def __aenter__(self) -> Self:
        self._conn: AsyncConnection = await self._engine.connect()
        self._tx: AsyncTransaction = await self._conn.begin()
        self.users = SqlUsers(self._conn)
        self.packs = SqlPacks(self._conn)
        self.games = SqlGames(self._conn)
        self.content = SqlContent(self._conn)
        self.party = SqlParty(self._conn)
        self.inventory = SqlInventory(self._conn)
        self.tokens = SqlTokens(self._conn)
        self.invites = SqlInvites(self._conn)
        self.usage = SqlUsage(self._conn)
        self.story = SqlStory(self._conn)
        self.entities = SqlEntities(self._conn)
        self.turns = SqlTurns(self._conn)
        self.memory = SqlMemory(self._conn)
        self.jobs = SqlJobs(self._conn)
        self.pictures = SqlPictures(self._conn)
        self.notes = SqlNotes(self._conn)
        self.audit = SqlAudit(self._conn)
        self.browse = SqlBrowse(self._conn)
        self.settings = SqlSettings(self._conn)
        return self

    async def lock_game(self, game_id: UUID) -> None:
        """Wait until no other transaction holds this game; held until commit or rollback."""
        await self._conn.execute(_LOCK, {"key": f"game:{game_id}"})

    async def lock_user(self, user_id: UUID) -> None:
        await self._conn.execute(_LOCK, {"key": f"user:{user_id}"})

    async def lock_pack(self, pack_id: str) -> None:
        await self._conn.execute(_LOCK, {"key": f"pack:{pack_id}"})

    async def commit(self) -> None:
        await self._tx.commit()
        self._tx = await self._conn.begin()  # later changes in this block stage afresh

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            await self._tx.rollback()  # nothing left to roll back after a final commit
        finally:
            await self._conn.close()


def sql_uow_factory(engine: AsyncEngine) -> UnitOfWorkFactory:
    return lambda: SqlUnitOfWork(engine)
