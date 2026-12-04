"""The admin's use cases: the dashboard, users and their limits, and the audit log.

Every change writes an `AuditEntry` in the same unit of work as the change itself, so the
log can't miss an action or record one that didn't happen. Nothing here ever returns a
password hash or a token.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from taleweaver_server.domain.errors import DomainError, ForbiddenError
from taleweaver_server.domain.models import (
    AuditEntry,
    Game,
    GameStatus,
    JobCounts,
    User,
    UserRole,
)
from taleweaver_server.domain.ports import Clock, PasswordHasher, UnitOfWork, UnitOfWorkFactory

from .accounts import check_credentials_shape
from .metering import day_start, month_start
from .settings import LiveSettings

ADMINS_ONLY = "Admins only."
NOT_YOURSELF = "You can't disable your own account."
RECENT_GAMES = 20


MAX_LIMIT = Decimal("100000000")  # the column is NUMERIC(10, 2)
CENTS = Decimal("0.01")


def check_limit(value: Decimal | None) -> None:
    """A spending limit the database can hold exactly (None: the server's default)."""
    if value is None:
        return
    if not value.is_finite() or value < 0:
        raise DomainError("A limit can't be negative.")
    if value >= MAX_LIMIT:
        raise DomainError("A limit must be below 100,000,000.")
    if value != value.quantize(CENTS):
        raise DomainError("A limit can have at most two decimals.")


def require_admin(user: User) -> None:
    if user.role != UserRole.ADMIN or user.disabled:
        raise ForbiddenError(ADMINS_ONLY)


async def audit(  # noqa: PLR0913, PLR0917 - one entry's whole content
    uow: UnitOfWork,
    clock: Clock,
    admin: User,
    action: str,
    target: str,
    detail: dict[str, Any] | None = None,
) -> None:
    await uow.audit.add(
        AuditEntry(
            id=uuid4(),
            at=clock(),
            admin_id=admin.id,
            action=action,
            target=target,
            detail=detail or {},
        )
    )


async def _user(uow: UnitOfWork, username: str) -> User:
    found = await uow.users.by_username(username)
    if found is None:
        raise DomainError(f"No user called {username!r}.")
    return found


# --- the dashboard ---------------------------------------------------------------------


@dataclass(frozen=True)
class GameRow:
    game_id: UUID
    title: str
    owner: str
    hero: str
    status: GameStatus
    turn: int
    last_played_at: datetime
    test: bool = False  # a test-mode game (a scenario's)


@dataclass(frozen=True)
class DashboardView:
    games: list[GameRow]
    spend_today: Decimal
    spend_month: Decimal
    jobs: JobCounts


async def game_rows(uow: UnitOfWork, found: list[Game]) -> list[GameRow]:
    rows = []
    for g in found:
        owner = await uow.users.get(g.owner_id)
        hero = await uow.party.hero(g.id)
        state = await uow.games.get_state(g.id)
        rows.append(
            GameRow(
                game_id=g.id,
                title=g.title,
                owner=owner.username if owner else "?",
                hero=hero.name,
                status=g.status,
                turn=state.turn,
                last_played_at=g.last_played_at,
                test=bool(g.options.sandbox),
            )
        )
    return rows


class Dashboard:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User) -> DashboardView:
        require_admin(admin)
        now = self._clock()
        async with self._uow_factory() as uow:
            return DashboardView(
                games=await game_rows(uow, await uow.games.recent(RECENT_GAMES)),
                spend_today=await uow.usage.spent_all(day_start(now)),
                spend_month=await uow.usage.spent_all(month_start(now)),
                jobs=await uow.jobs.counts(now),
            )


# --- users -----------------------------------------------------------------------------


@dataclass(frozen=True)
class UserRow:
    user: User
    spent_today: Decimal
    spent_month: Decimal
    daily_limit: Decimal
    monthly_limit: Decimal
    daily_is_default: bool
    monthly_is_default: bool


@dataclass(frozen=True)
class UserDetailView:
    row: UserRow
    games: list[GameRow]


class _Limits:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock, live: LiveSettings) -> None:
        self._uow_factory, self._clock, self._live = uow_factory, clock, live

    async def _row(self, uow: UnitOfWork, user: User) -> UserRow:
        now, settings = self._clock(), self._live.snapshot
        daily, monthly = user.daily_limit_usd, user.monthly_limit_usd
        return UserRow(
            user=user,
            spent_today=await uow.usage.spent(user.id, day_start(now)),
            spent_month=await uow.usage.spent(user.id, month_start(now)),
            daily_limit=daily if daily is not None else settings.daily_limit,
            monthly_limit=monthly if monthly is not None else settings.monthly_limit,
            daily_is_default=daily is None,
            monthly_is_default=monthly is None,
        )


class ListUsers(_Limits):
    async def execute(self, admin: User) -> list[UserRow]:
        require_admin(admin)
        async with self._uow_factory() as uow:
            return [await self._row(uow, u) for u in await uow.users.list()]


class UserDetail(_Limits):
    async def execute(self, admin: User, username: str) -> UserDetailView:
        require_admin(admin)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            games = await game_rows(uow, await uow.games.list_for_owner(user.id))
            return UserDetailView(await self._row(uow, user), games)


class SetLimits(_Limits):
    async def execute(
        self, admin: User, username: str, daily: Decimal | None, monthly: Decimal | None
    ) -> None:
        """None means the server's default."""
        require_admin(admin)
        for value in (daily, monthly):
            check_limit(value)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            await uow.users.set_limits(user.id, daily, monthly)
            detail = {"daily": str(daily) if daily is not None else "default"}
            detail["monthly"] = str(monthly) if monthly is not None else "default"
            await audit(uow, self._clock, admin, "set_limits", user.username, detail)
            await uow.commit()


class CreateUser:
    def __init__(
        self, uow_factory: UnitOfWorkFactory, hasher: PasswordHasher, clock: Clock
    ) -> None:
        self._uow_factory, self._hasher, self._clock = uow_factory, hasher, clock

    async def execute(self, admin: User, username: str, password: str, role: UserRole) -> User:
        require_admin(admin)
        check_credentials_shape(username, password)
        async with self._uow_factory() as uow:
            user = User(
                id=uuid4(),
                username=username,
                role=role,
                password_hash=await self._hasher.hash(password),
                created_at=self._clock(),
            )
            await uow.users.add(user)  # DomainError when taken: nothing is committed
            await audit(uow, self._clock, admin, "create_user", username, {"role": role.value})
            await uow.commit()
        return user


class SetDisabled:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, username: str, disabled: bool) -> None:
        """Disabling also signs them out everywhere (every token is revoked)."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            if disabled and user.id == admin.id:
                raise DomainError(NOT_YOURSELF)
            await uow.users.set_disabled(user.id, disabled)
            if disabled:
                await uow.tokens.delete_for_user(user.id)
            action = "disable_user" if disabled else "enable_user"
            await audit(uow, self._clock, admin, action, user.username)
            await uow.commit()


class ResetPassword:
    def __init__(
        self, uow_factory: UnitOfWorkFactory, hasher: PasswordHasher, clock: Clock
    ) -> None:
        self._uow_factory, self._hasher, self._clock = uow_factory, hasher, clock

    async def execute(self, admin: User, username: str, password: str) -> None:
        """A new password, and every old session signed out."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            check_credentials_shape(user.username, password)
            hashed = await self._hasher.hash(password)
            await uow.users.set_password_hash(user.id, hashed)
            await uow.tokens.delete_for_user(user.id)
            await audit(uow, self._clock, admin, "reset_password", user.username)
            await uow.commit()


class AuditLog:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, admin: User, limit: int, offset: int) -> list[AuditEntry]:
        require_admin(admin)
        async with self._uow_factory() as uow:
            return await uow.audit.recent(limit, offset)
