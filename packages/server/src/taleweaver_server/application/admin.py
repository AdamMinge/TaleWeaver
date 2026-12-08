"""The admin's use cases: the dashboard, users and their limits, and the audit log.

Every change writes an `AuditEntry` in the same unit of work as the change itself, so the
log can't miss an action or record one that didn't happen. Nothing here ever returns a
password hash or a token.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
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
    UserSort,
)
from taleweaver_server.domain.ports import Clock, PasswordHasher, UnitOfWork, UnitOfWorkFactory

from .accounts import check_credentials_shape
from .metering import day_start, month_start
from .paging import Paging, page_of
from .settings import LiveSettings

ADMINS_ONLY = "Admins only."
NOT_YOURSELF = "You can't disable your own account."
RECENT_GAMES = 20
CHART_DAYS = 30
TOP_SPENDERS = 5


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


async def game_rows(uow: UnitOfWork, found: list[Game]) -> list[GameRow]:
    """The games as table rows, their owners, heroes and turns read in one query."""
    facts = await uow.games.facts([g.id for g in found])
    return [
        GameRow(
            game_id=g.id,
            title=g.title,
            owner=facts[g.id].owner,
            hero=facts[g.id].hero,
            status=g.status,
            turn=facts[g.id].turn,
            last_played_at=g.last_played_at,
            test=bool(g.options.sandbox),
        )
        for g in found
        if g.id in facts
    ]


@dataclass(frozen=True)
class DaySpend:
    day: date
    amount: Decimal
    height: float  # against the busiest day shown: 0 to 1, for the chart


async def spend_days(uow: UnitOfWork, now: datetime, user_id: UUID | None = None) -> list[DaySpend]:
    """The last CHART_DAYS days' spend (one user's, or everyone's), empty days included."""
    first = day_start(now) - timedelta(days=CHART_DAYS - 1)
    totals = await uow.usage.daily(first, user_id)
    days = [first.date() + timedelta(days=i) for i in range(CHART_DAYS)]
    amounts = [totals.get(d, Decimal(0)) for d in days]
    top = max(amounts) or Decimal(1)
    return [DaySpend(d, a, float(a / top)) for d, a in zip(days, amounts, strict=True)]


@dataclass(frozen=True)
class DashboardView:
    games: list[GameRow]
    spend_today: Decimal
    spend_month: Decimal
    jobs: JobCounts
    days: list[DaySpend]
    top: list[tuple[str, Decimal]]  # this month's biggest spenders, by username
    active_today: int  # players who played today
    players: int  # every account


class Dashboard:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User) -> DashboardView:
        require_admin(admin)
        now = self._clock()
        async with self._uow_factory() as uow:
            top = await uow.usage.top_users(month_start(now), TOP_SPENDERS)
            names = {u: await uow.users.get(u) for u, _ in top}
            return DashboardView(
                games=await game_rows(uow, await uow.games.recent(RECENT_GAMES)),
                spend_today=await uow.usage.spent_all(day_start(now)),
                spend_month=await uow.usage.spent_all(month_start(now)),
                jobs=await uow.jobs.counts(now),
                days=await spend_days(uow, now),
                top=[(n.username if (n := names[u]) else "?", amount) for u, amount in top],
                active_today=await uow.games.active_owners(day_start(now)),
                players=await uow.users.count("", None),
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
class UsersPage:
    rows: list[UserRow]
    paging: Paging


@dataclass(frozen=True)
class UserDetailView:
    row: UserRow
    games: list[GameRow]
    days: list[DaySpend]  # their last 30 days


class _Limits:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock, live: LiveSettings) -> None:
        self._uow_factory, self._clock, self._live = uow_factory, clock, live

    async def _rows(self, uow: UnitOfWork, found: list[User]) -> list[UserRow]:
        """Their rows, each one's spend read for the whole page at once."""
        now, settings = self._clock(), self._live.snapshot
        ids = [u.id for u in found]
        today = await uow.usage.spent_by_user(ids, day_start(now))
        month = await uow.usage.spent_by_user(ids, month_start(now))
        rows = []
        for user in found:
            daily, monthly = user.daily_limit_usd, user.monthly_limit_usd
            rows.append(
                UserRow(
                    user=user,
                    spent_today=today.get(user.id, Decimal(0)),
                    spent_month=month.get(user.id, Decimal(0)),
                    daily_limit=daily if daily is not None else settings.daily_limit,
                    monthly_limit=monthly if monthly is not None else settings.monthly_limit,
                    daily_is_default=daily is None,
                    monthly_is_default=monthly is None,
                )
            )
        return rows


class ListUsers(_Limits):
    async def execute(
        self,
        admin: User,
        *,
        text: str = "",
        role: UserRole | None = None,
        sort: UserSort = "name",
        page: int = 1,
    ) -> UsersPage:
        require_admin(admin)
        async with self._uow_factory() as uow:
            paging = page_of(page, await uow.users.count(text, role))
            found = await uow.users.search(text, role, sort, paging.size, paging.offset)
            return UsersPage(await self._rows(uow, found), paging)


class UserDetail(_Limits):
    async def execute(self, admin: User, username: str) -> UserDetailView:
        require_admin(admin)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            games = await game_rows(uow, await uow.games.list_for_owner(user.id))
            (row,) = await self._rows(uow, [user])
            return UserDetailView(row, games, await spend_days(uow, self._clock(), user.id))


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


AUDIT_PAGE = 50


@dataclass(frozen=True)
class AuditPage:
    entries: list[AuditEntry]
    names: dict[UUID, str]  # the usernames of the admins on this page
    paging: Paging


class AuditLog:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, admin: User, page: int = 1, size: int = AUDIT_PAGE) -> AuditPage:
        """Newest first."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            paging = page_of(page, await uow.audit.count(), size)
            entries = await uow.audit.recent(paging.size, paging.offset)
            names = {}
            for admin_id in {e.admin_id for e in entries}:
                found = await uow.users.get(admin_id)
                names[admin_id] = found.username if found else "?"
            return AuditPage(entries, names, paging)
