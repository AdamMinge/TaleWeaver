"""SQL repositories: Users, their login tokens and invites."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import delete, exists, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import (
    AuthToken,
    Invite,
    User,
    UserRole,
    UserSort,
)

from ..tables import (
    audit_log,
    auth_tokens,
    games,
    invites,
    server_settings,
    users,
)

USER_ORDER = {
    "name": (func.lower(users.c.username),),
    "newest": (users.c.created_at.desc(), func.lower(users.c.username)),
    "oldest": (users.c.created_at, func.lower(users.c.username)),
}


class SqlUsers:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, user: User) -> None:
        if await self.by_username(user.username) is not None:
            raise DomainError("username already taken")
        try:
            await self.conn.execute(insert(users).values(**user.model_dump()))
        except IntegrityError as e:  # a concurrent sign-up won the race
            raise DomainError("username already taken") from e

    async def get(self, id: UUID) -> User | None:
        row = (await self.conn.execute(select(users).where(users.c.id == id))).one_or_none()
        return User.model_validate(row._asdict()) if row else None

    async def by_username(self, username: str) -> User | None:
        query = select(users).where(func.lower(users.c.username) == username.lower())
        row = (await self.conn.execute(query)).one_or_none()
        return User.model_validate(row._asdict()) if row else None

    @staticmethod
    def _filter(query: Any, text: str, role: UserRole | None) -> Any:
        if text:
            query = query.where(
                func.lower(users.c.username).contains(text.lower(), autoescape=True)
            )
        if role is not None:
            query = query.where(users.c.role == role.value)
        return query

    async def search(
        self, text: str, role: UserRole | None, sort: UserSort, limit: int, offset: int
    ) -> list[User]:
        query = self._filter(select(users), text, role).order_by(*USER_ORDER[sort])
        rows = await self.conn.execute(query.limit(limit).offset(offset))
        return [User.model_validate(r._asdict()) for r in rows]

    async def count(self, text: str, role: UserRole | None) -> int:
        query = self._filter(select(func.count()).select_from(users), text, role)
        return int((await self.conn.execute(query)).scalar_one())

    async def delete(self, id: UUID) -> None:
        """Tokens and spend go with the user (their foreign keys cascade); games and the
        invites they made are deleted here, and one they used is unlinked."""
        acted = select(
            or_(
                exists().where(audit_log.c.admin_id == id),
                exists().where(server_settings.c.updated_by == id),
            )
        )
        if (await self.conn.execute(acted)).scalar_one():
            raise DomainError("someone in the audit log stays: disable them instead")
        await self.conn.execute(delete(games).where(games.c.owner_id == id))
        await self.conn.execute(delete(invites).where(invites.c.created_by == id))
        await self.conn.execute(update(invites).where(invites.c.used_by == id).values(used_by=None))
        await self.conn.execute(delete(users).where(users.c.id == id))

    async def list(self) -> list[User]:
        query = select(users).order_by(func.lower(users.c.username))
        return [User.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def _set(self, id: UUID, **values: Any) -> None:
        result = await self.conn.execute(update(users).where(users.c.id == id).values(**values))
        if result.rowcount == 0:
            raise NotFoundError("user", id)

    async def set_disabled(self, id: UUID, disabled: bool) -> None:
        await self._set(id, disabled=disabled)

    async def set_role(self, id: UUID, role: UserRole) -> None:
        await self._set(id, role=role.value)

    async def set_password_hash(self, id: UUID, password_hash: str) -> None:
        await self._set(id, password_hash=password_hash)

    async def set_limits(self, id: UUID, daily: Decimal | None, monthly: Decimal | None) -> None:
        await self._set(id, daily_limit_usd=daily, monthly_limit_usd=monthly)


class SqlTokens:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, token: AuthToken) -> None:
        await self.conn.execute(insert(auth_tokens).values(**token.model_dump()))

    async def by_hash(self, token_hash: str) -> AuthToken | None:
        query = select(auth_tokens).where(auth_tokens.c.token_hash == token_hash)
        row = (await self.conn.execute(query)).one_or_none()
        return AuthToken.model_validate(row._asdict()) if row else None

    async def touch(self, id: UUID, at: datetime) -> None:
        await self.conn.execute(
            update(auth_tokens).where(auth_tokens.c.id == id).values(last_used_at=at)
        )

    async def delete(self, id: UUID) -> None:
        await self.conn.execute(delete(auth_tokens).where(auth_tokens.c.id == id))

    async def delete_for_user(self, user_id: UUID) -> None:
        await self.conn.execute(delete(auth_tokens).where(auth_tokens.c.user_id == user_id))


class SqlInvites:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, invite: Invite) -> None:
        await self.conn.execute(insert(invites).values(**invite.model_dump(mode="python")))

    async def by_hash(self, code_hash: str) -> Invite | None:
        query = select(invites).where(invites.c.code_hash == code_hash)
        row = (await self.conn.execute(query)).one_or_none()
        return Invite.model_validate(row._asdict()) if row else None

    async def mark_used(self, id: UUID, user_id: UUID, at: datetime) -> None:
        result = await self.conn.execute(
            update(invites)
            .where(invites.c.id == id, invites.c.used_by.is_(None))
            .values(used_by=user_id, used_at=at)
        )
        if result.rowcount == 0:
            raise DomainError("invite already used")

    async def open(self, now: datetime) -> list[Invite]:
        query = (
            select(invites)
            .where(invites.c.used_by.is_(None), invites.c.used_at.is_(None))
            .where(invites.c.expires_at > now)
            .order_by(invites.c.created_at.desc(), invites.c.id)
        )
        return [Invite.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def revoke(self, id: UUID) -> bool:
        result = await self.conn.execute(
            delete(invites).where(invites.c.id == id, invites.c.used_at.is_(None))
        )
        return bool(result.rowcount)
