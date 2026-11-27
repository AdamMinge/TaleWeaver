"""The admin's use cases: the dashboard, users, limits, and the audit log behind them."""

import asyncio
import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from builders import FakeClock, user
from fakes import MemoryStore, PlainHasher, memory_uow_factory
from pack_builders import pack_files
from taleweaver_server.application.accounts import (
    Authenticate,
    CreateInvite,
    Login,
    LoginThrottle,
    TokenCodec,
)
from taleweaver_server.application.admin import (
    AuditLog,
    CreateUser,
    Dashboard,
    ListUsers,
    ResetPassword,
    SetDisabled,
    SetLimits,
    UserDetail,
)
from taleweaver_server.application.games import CreateGame, NewGame
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.errors import DomainError, ForbiddenError, UnauthorizedError
from taleweaver_server.domain.llm import LLMUsage
from taleweaver_server.domain.models import UsageRecord, User, UserRole

DEFAULTS = (Decimal("2.00"), Decimal("20.00"))
PASSWORD = "correct horse battery"


@dataclass
class Office:
    store: MemoryStore
    clock: FakeClock
    admin: User
    codec: TokenCodec

    @property
    def factory(self) -> Any:
        return memory_uow_factory(self.store)

    async def add(self, u: User) -> User:
        async with self.factory() as uow:
            await uow.users.add(u)
            await uow.commit()
        return u

    async def login(self, username: str, password: str = PASSWORD) -> str:
        login = Login(
            self.factory, PlainHasher(), self.codec, LoginThrottle(self.clock), self.clock
        )
        _, token = await login.execute(username, password)
        return token

    async def audit(self) -> list[Any]:
        return await AuditLog(self.factory).execute(self.admin, 50, 0)


async def office() -> Office:
    store, clock = MemoryStore(), FakeClock()
    o = Office(
        store,
        clock,
        user("root", role=UserRole.ADMIN, password_hash=f"plain:{PASSWORD}"),
        TokenCodec(b"s" * 40),
    )
    await o.add(o.admin)
    return o


def spend(who: User, cost: str, at: Any) -> UsageRecord:
    return UsageRecord(
        id=uuid4(),
        user_id=who.id,
        game_id=None,
        role="decide",
        provider="x",
        model="m",
        usage=LLMUsage(input_tokens=1, output_tokens=1),
        cost_usd=Decimal(cost),
        created_at=at,
    )


async def test_dashboard_on_an_empty_server_is_zeros() -> None:
    o = await office()
    view = await Dashboard(o.factory, o.clock).execute(o.admin)
    assert view.games == [] and view.spend_today == view.spend_month == Decimal("0")
    assert (view.jobs.queued, view.jobs.running, view.jobs.failed) == (0, 0, 0)
    assert view.jobs.oldest_queued_seconds == 0


async def test_dashboard_counts_spend_games_and_jobs() -> None:
    o = await office()
    mira = await o.add(user("mira"))
    await PublishPackVersion(o.factory, o.clock).execute(pack_files())
    game_id = await CreateGame(o.factory, o.clock, lambda: 7).execute(
        NewGame(
            owner_id=mira.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
        )
    )
    async with o.factory() as uow:
        await uow.usage.add(spend(mira, "0.50", o.clock()))
        await uow.usage.add(spend(o.admin, "0.25", o.clock() - timedelta(days=40)))
        await uow.jobs.enqueue("embed", None, "k", {}, o.clock())
        await uow.commit()
    o.clock.advance(seconds=30)
    view = await Dashboard(o.factory, o.clock).execute(o.admin)
    (row,) = view.games
    assert (row.game_id, row.title, row.owner, row.hero) == (
        game_id,
        "Drowned Road",
        "mira",
        "Mira",
    )
    assert view.spend_today == Decimal("0.50") and view.spend_month == Decimal("0.50")
    assert view.jobs.queued == 1 and view.jobs.oldest_queued_seconds == 30


async def test_create_user_and_its_audit_row() -> None:
    o = await office()
    made = await CreateUser(o.factory, PlainHasher(), o.clock).execute(
        o.admin, "bram", PASSWORD, UserRole.PLAYER
    )
    assert made.username == "bram" and await o.login("bram")
    (entry,) = await o.audit()
    assert (entry.action, entry.target, entry.admin_id) == ("create_user", "bram", o.admin.id)
    assert entry.detail == {"role": "player"}
    with pytest.raises(DomainError):
        await CreateUser(o.factory, PlainHasher(), o.clock).execute(
            o.admin, "bram", PASSWORD, UserRole.PLAYER
        )
    with pytest.raises(DomainError):
        await CreateUser(o.factory, PlainHasher(), o.clock).execute(
            o.admin, "x", "short", UserRole.PLAYER
        )


async def test_disable_revokes_tokens_and_refuses_self() -> None:
    o = await office()
    await o.add(user("mira", password_hash=f"plain:{PASSWORD}"))
    token = await o.login("mira")
    await SetDisabled(o.factory, o.clock).execute(o.admin, "mira", True)
    with pytest.raises(UnauthorizedError):
        await Authenticate(o.factory, o.codec, o.clock).execute(token)
    with pytest.raises(DomainError, match=re.escape("You can't disable your own account.")):
        await SetDisabled(o.factory, o.clock).execute(o.admin, "root", True)
    o.clock.advance(seconds=1)  # the log is newest first
    await SetDisabled(o.factory, o.clock).execute(o.admin, "mira", False)
    assert await o.login("mira")
    assert [e.action for e in await o.audit()] == ["enable_user", "disable_user"]


async def test_reset_password_revokes_and_logs_in_with_the_new_one() -> None:
    o = await office()
    await o.add(user("mira", password_hash=f"plain:{PASSWORD}"))
    old = await o.login("mira")
    mine = await o.login("root")
    await ResetPassword(o.factory, PlainHasher(), o.clock).execute(
        o.admin, "mira", "a brand new secret"
    )
    with pytest.raises(UnauthorizedError):
        await Authenticate(o.factory, o.codec, o.clock).execute(old)
    assert (await Authenticate(o.factory, o.codec, o.clock).execute(mine)).username == "root"
    assert await o.login("mira", "a brand new secret")
    (entry,) = await o.audit()
    assert entry.action == "reset_password" and "secret" not in str(entry.detail)


async def test_set_limits_overrides_and_clears() -> None:
    o = await office()
    mira = await o.add(user("mira"))
    await SetLimits(o.factory, o.clock, DEFAULTS).execute(o.admin, "mira", Decimal("5"), None)
    (row,) = [
        r
        for r in await ListUsers(o.factory, o.clock, DEFAULTS).execute(o.admin)
        if r.user.id == mira.id
    ]
    assert (row.daily_limit, row.monthly_limit) == (Decimal("5"), Decimal("20.00"))
    assert row.daily_is_default is False and row.monthly_is_default is True
    o.clock.advance(seconds=1)
    await SetLimits(o.factory, o.clock, DEFAULTS).execute(o.admin, "mira", None, None)
    detail = await UserDetail(o.factory, o.clock, DEFAULTS).execute(o.admin, "mira")
    assert detail.row.daily_limit == Decimal("2.00") and detail.row.daily_is_default
    assert detail.games == []
    actions = [e.action for e in await o.audit()]
    assert actions == ["set_limits", "set_limits"]
    with pytest.raises(DomainError):
        await SetLimits(o.factory, o.clock, DEFAULTS).execute(o.admin, "mira", Decimal("-1"), None)


async def test_invite_is_audited_without_its_code() -> None:
    o = await office()
    code, _ = await CreateInvite(o.factory, o.codec, o.clock).execute(o.admin.id, UserRole.PLAYER)
    (entry,) = await o.audit()
    assert entry.action == "invite" and entry.target == "player"
    assert code not in str(entry.model_dump())


async def test_players_are_forbidden() -> None:
    o = await office()
    mira = await o.add(user("mira"))
    for call in (
        Dashboard(o.factory, o.clock).execute(mira),
        ListUsers(o.factory, o.clock, DEFAULTS).execute(mira),
        SetDisabled(o.factory, o.clock).execute(mira, "root", True),
        AuditLog(o.factory).execute(mira, 10, 0),
    ):
        with pytest.raises(ForbiddenError):
            await call
    with pytest.raises(DomainError, match="No user called"):
        await UserDetail(o.factory, o.clock, DEFAULTS).execute(o.admin, "nobody")


async def test_a_stale_reset_cannot_re_enable() -> None:
    """A reset that read the user before a disable committed leaves them disabled."""
    o = await office()
    await o.add(user("mira", password_hash=f"plain:{PASSWORD}"))
    hashing, release = asyncio.Event(), asyncio.Event()

    class SlowHasher(PlainHasher):
        async def hash(self, password: str) -> str:
            hashing.set()
            await release.wait()
            return await super().hash(password)

    reset = asyncio.create_task(
        ResetPassword(o.factory, SlowHasher(), o.clock).execute(
            o.admin, "mira", "a brand new secret"
        )
    )
    await hashing.wait()  # the reset has read mira (still enabled) and is hashing
    await SetDisabled(o.factory, o.clock).execute(o.admin, "mira", True)
    release.set()
    await reset
    async with o.factory() as uow:
        mira = await uow.users.by_username("mira")
    assert mira is not None and mira.disabled and mira.password_hash == "plain:a brand new secret"
