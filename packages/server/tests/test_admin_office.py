"""The admin's newer use cases: paged and sorted lists, the dashboard's spend chart and top
spenders, a user's page, roles, deleting users, signing them out, invites and jobs."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from builders import T0, user
from office_helpers import LIVE, Office, office, spend
from pack_builders import pack_files
from taleweaver_server.application.accounts import CreateInvite
from taleweaver_server.application.admin import AuditLog, Dashboard, ListUsers, UserDetail
from taleweaver_server.application.admin_games import SearchGames
from taleweaver_server.application.admin_jobs import CancelJob, JobsPage, RetryJob
from taleweaver_server.application.admin_users import (
    ChangeRole,
    DeleteUser,
    OpenInvites,
    RevokeInvite,
    SignOutEverywhere,
)
from taleweaver_server.application.games import CreateGame, NewGame
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.paging import page_of
from taleweaver_server.domain.errors import DomainError, ForbiddenError
from taleweaver_server.domain.models import AuthToken, UserRole


def test_paging_clamps_and_counts() -> None:
    p = page_of(3, total=51, size=25)
    assert (p.number, p.pages, p.offset, p.first_item, p.last_item) == (3, 3, 50, 51, 51)
    assert p.has_prev and not p.has_next
    assert page_of(99, total=10, size=25).number == 1
    assert page_of(0, total=0, size=25).pages == 1
    assert page_of(1, total=0, size=25).first_item == 0


async def new_game(o: Office, owner: str, title: str = "Drowned Road") -> None:
    found = None
    async with o.factory() as uow:
        found = await uow.users.by_username(owner)
    assert found is not None
    await CreateGame(o.factory, o.clock, lambda: 7).execute(
        NewGame(
            owner_id=found.id, pack_id="base", archetype_id="soldier", hero_name="Mira", title=title
        )
    )


# --- lists ------------------------------------------------------------------------------


async def test_users_are_searched_sorted_and_paged_with_their_spend() -> None:
    o = await office()
    for i in range(30):
        await o.add(user(f"player{i:02}", created_at=T0 + timedelta(minutes=i)))
    async with o.factory() as uow:
        mira = await uow.users.by_username("player07")
        await uow.usage.add(spend(mira, "0.40", o.clock()))  # type: ignore[arg-type]
        await uow.commit()
    users = ListUsers(o.factory, o.clock, LIVE)
    first = await users.execute(o.admin)
    assert first.paging.total == 31 and first.paging.pages == 2
    assert [r.user.username for r in first.rows][:2] == ["player00", "player01"]
    found = await users.execute(o.admin, text="player07")
    (row,) = found.rows
    assert row.spent_today == row.spent_month == Decimal("0.40")
    newest = await users.execute(o.admin, sort="newest", role=UserRole.PLAYER)
    assert newest.rows[0].user.username == "player29"
    admins = await users.execute(o.admin, role=UserRole.ADMIN)
    assert [r.user.username for r in admins.rows] == ["root"]


async def test_games_are_sorted_and_paged() -> None:
    o = await office()
    await o.add(user("mira"))
    await PublishPackVersion(o.factory, o.clock).execute(pack_files())
    for title in ("Bravo", "Alpha", "Charlie"):
        o.clock.advance(seconds=1)
        await new_game(o, "mira", title)
    search = SearchGames(o.factory)
    recent = await search.execute(o.admin, "", "", "", 1)
    assert [r.title for r in recent.rows] == ["Charlie", "Alpha", "Bravo"]
    assert recent.paging.total == 3 and recent.paging.pages == 1
    by_title = await search.execute(o.admin, "", "mira", "", 1, sort="title")
    assert [r.title for r in by_title.rows] == ["Alpha", "Bravo", "Charlie"]
    assert (await search.execute(o.admin, "", "nobody", "", 1)).paging.total == 0


async def test_the_audit_log_is_paged_and_names_its_admins() -> None:
    o = await office()
    for i in range(3):
        await o.add(user(f"p{i}"))
        await ChangeRole(o.factory, o.clock).execute(o.admin, f"p{i}", UserRole.ADMIN)
    log = await AuditLog(o.factory).execute(o.admin, page=2, size=2)
    assert log.paging.total == 3 and log.paging.number == 2 and len(log.entries) == 1
    assert log.names == {o.admin.id: "root"}


# --- the dashboard and a user's page ---------------------------------------------------------


async def test_the_dashboard_shows_thirty_days_of_spend_and_the_top_spenders() -> None:
    o = await office()
    mira, hal = await o.add(user("mira")), await o.add(user("hal"))
    await PublishPackVersion(o.factory, o.clock).execute(pack_files())
    await new_game(o, "mira")
    async with o.factory() as uow:
        await uow.usage.add(spend(mira, "0.50", o.clock()))
        await uow.usage.add(spend(hal, "0.20", o.clock() - timedelta(days=2)))
        await uow.usage.add(spend(hal, "9.00", o.clock() - timedelta(days=45)))
        await uow.commit()
    view = await Dashboard(o.factory, o.clock).execute(o.admin)
    assert len(view.days) == 30 and view.days[-1].day == o.clock().date()
    assert view.days[-1].amount == Decimal("0.50") and view.days[-1].height == 1.0
    assert view.days[-3].amount == Decimal("0.20") and view.days[-3].height == pytest.approx(0.4)
    assert view.days[0].amount == Decimal("0")
    assert view.top[0] == ("mira", Decimal("0.50"))
    assert view.active_today == 1 and view.players == 3


async def test_a_users_page_has_their_games_and_spend() -> None:
    o = await office()
    mira = await o.add(user("mira"))
    await PublishPackVersion(o.factory, o.clock).execute(pack_files())
    await new_game(o, "mira", "First")
    async with o.factory() as uow:
        await uow.usage.add(spend(mira, "0.30", o.clock()))
        await uow.commit()
    detail = await UserDetail(o.factory, o.clock, LIVE).execute(o.admin, "mira")
    assert [g.title for g in detail.games] == ["First"] and detail.games[0].hero == "Mira"
    assert len(detail.days) == 30 and detail.days[-1].amount == Decimal("0.30")


# --- roles, deleting, signing out ------------------------------------------------------------


async def test_a_role_changes_and_is_audited_but_never_your_own() -> None:
    o = await office()
    await o.add(user("mira"))
    await ChangeRole(o.factory, o.clock).execute(o.admin, "mira", UserRole.ADMIN)
    async with o.factory() as uow:
        assert (await uow.users.by_username("mira")).role == UserRole.ADMIN  # type: ignore[union-attr]
    (entry,) = await o.audit()
    assert (entry.action, entry.target, entry.detail) == ("set_role", "mira", {"role": "admin"})
    with pytest.raises(DomainError, match="your own role"):
        await ChangeRole(o.factory, o.clock).execute(o.admin, "root", UserRole.PLAYER)


async def test_a_player_is_deleted_with_their_games_but_never_yourself() -> None:
    o = await office()
    await o.add(user("mira"))
    await PublishPackVersion(o.factory, o.clock).execute(pack_files())
    await new_game(o, "mira")
    await DeleteUser(o.factory, o.clock).execute(o.admin, "mira")
    async with o.factory() as uow:
        assert await uow.users.by_username("mira") is None
        assert await uow.games.count(None, None, "") == 0
    (entry,) = await o.audit()
    assert (entry.action, entry.target) == ("delete_user", "mira")
    with pytest.raises(DomainError, match="yourself"):
        await DeleteUser(o.factory, o.clock).execute(o.admin, "root")


async def test_signing_out_everywhere_revokes_every_token() -> None:
    o = await office()
    mira = await o.add(user("mira"))
    async with o.factory() as uow:
        for h in ("a", "b"):
            await uow.tokens.add(
                AuthToken(id=uuid4(), user_id=mira.id, token_hash=h, created_at=T0, last_used_at=T0)
            )
        await uow.commit()
    await SignOutEverywhere(o.factory, o.clock).execute(o.admin, "mira")
    assert not [t for t in o.store.data.tokens.values() if t.user_id == mira.id]
    assert [e.action for e in await o.audit()] == ["sign_out"]


# --- invites ----------------------------------------------------------------------------


async def test_open_invites_are_listed_with_their_maker_and_revoked() -> None:
    o = await office()
    await CreateInvite(o.factory, o.codec, o.clock).execute(o.admin.id, UserRole.PLAYER)
    (row,) = await OpenInvites(o.factory, o.clock).execute(o.admin)
    assert (row.role, row.created_by) == (UserRole.PLAYER, "root")
    o.clock.advance(seconds=1)  # the audit log is newest first: no tie to break
    await RevokeInvite(o.factory, o.clock).execute(o.admin, row.id)
    assert await OpenInvites(o.factory, o.clock).execute(o.admin) == []
    assert [e.action for e in await o.audit()] == ["revoke_invite", "invite"]
    with pytest.raises(DomainError, match="already used or gone"):
        await RevokeInvite(o.factory, o.clock).execute(o.admin, row.id)


# --- jobs ---------------------------------------------------------------------------------


async def test_jobs_are_listed_retried_and_cancelled() -> None:
    o = await office()
    async with o.factory() as uow:
        await uow.jobs.enqueue("picture", None, "pack/p/item/a", {}, o.clock())
        await uow.commit()
    async with o.factory() as uow:
        await uow.jobs.enqueue("recap", None, "r", {}, o.clock())
        await uow.commit()
    async with o.factory() as uow:
        job = await uow.jobs.claim(o.clock(), o.clock(), kinds={"picture"})
        assert job is not None
        await uow.jobs.give_up(job.id, "boom", o.clock())
        await uow.commit()
    view = await JobsPage(o.factory).execute(o.admin, status="failed")
    (failed,) = view.jobs
    assert failed.last_error == "boom" and view.paging.total == 1
    assert view.counts == {"queued": 1, "running": 0, "done": 0, "failed": 1}
    await RetryJob(o.factory, o.clock).execute(o.admin, failed.id)
    queued = await JobsPage(o.factory).execute(o.admin, status="queued", kind="recap")
    o.clock.advance(seconds=1)  # the audit log is newest first: no tie to break
    await CancelJob(o.factory, o.clock).execute(o.admin, queued.jobs[0].id)
    after = await JobsPage(o.factory).execute(o.admin)
    assert [(j.key, j.status) for j in after.jobs] == [("pack/p/item/a", "queued")]
    assert [e.action for e in await o.audit()] == ["cancel_job", "retry_job"]
    with pytest.raises(DomainError):
        await CancelJob(o.factory, o.clock).execute(o.admin, uuid4())


async def test_players_get_none_of_it() -> None:
    o = await office()
    mira = await o.add(user("mira"))
    for call in (
        ChangeRole(o.factory, o.clock).execute(mira, "root", UserRole.PLAYER),
        DeleteUser(o.factory, o.clock).execute(mira, "root"),
        SignOutEverywhere(o.factory, o.clock).execute(mira, "root"),
        OpenInvites(o.factory, o.clock).execute(mira),
        RevokeInvite(o.factory, o.clock).execute(mira, uuid4()),
        JobsPage(o.factory).execute(mira),
        RetryJob(o.factory, o.clock).execute(mira, uuid4()),
        CancelJob(o.factory, o.clock).execute(mira, uuid4()),
    ):
        with pytest.raises(ForbiddenError):
            await call
