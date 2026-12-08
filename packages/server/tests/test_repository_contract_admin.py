"""The admin's queries, on the in-memory fakes and Postgres alike: counts for paging,
sorting, one-query rows, spend summaries, roles, deleting users, open invites and jobs."""

from datetime import timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from builders import T0, at, game, state, user
from repo_helpers import setup_game, sheet
from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.llm import LLMUsage
from taleweaver_server.domain.models import (
    AuditEntry,
    AuthToken,
    GameFacts,
    GameStatus,
    Invite,
    UsageRecord,
    UserRole,
)
from taleweaver_server.domain.ports import UnitOfWorkFactory


async def test_a_token_keeps_its_scope(uow_factory: UnitOfWorkFactory) -> None:
    u = user()
    token = AuthToken(
        id=uuid4(),
        user_id=u.id,
        token_hash="h",
        created_at=at(0),
        last_used_at=at(0),
        scope="admin",
    )
    async with uow_factory() as uow:
        await uow.users.add(u)
        await uow.tokens.add(token)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.tokens.by_hash("h") == token


# --- users ------------------------------------------------------------------------------


async def add_users(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        for i, name in enumerate(["cara", "Abel", "bryn", "dax"]):
            role = UserRole.ADMIN if name == "dax" else UserRole.PLAYER
            await uow.users.add(user(name, role, created_at=at(i)))
        await uow.commit()


async def test_users_are_searched_sorted_counted_and_paged(uow_factory: UnitOfWorkFactory) -> None:
    await add_users(uow_factory)
    async with uow_factory() as uow:
        names = [u.username for u in await uow.users.search("", None, "name", 10, 0)]
        assert names == ["Abel", "bryn", "cara", "dax"]
        assert [u.username for u in await uow.users.search("", None, "newest", 2, 1)] == [
            "bryn",
            "Abel",
        ]
        assert [u.username for u in await uow.users.search("", None, "oldest", 1, 0)] == ["cara"]
        assert [u.username for u in await uow.users.search("A", None, "name", 10, 0)] == [
            "Abel",
            "cara",
            "dax",
        ]
        assert [u.username for u in await uow.users.search("", UserRole.ADMIN, "name", 9, 0)] == [
            "dax"
        ]
        assert await uow.users.count("", None) == 4
        assert await uow.users.count("a", UserRole.PLAYER) == 2
        assert await uow.users.count("100%", None) == 0  # wildcards are plain text


async def test_a_role_changes(uow_factory: UnitOfWorkFactory) -> None:
    u = user()
    async with uow_factory() as uow:
        await uow.users.add(u)
        await uow.commit()
    async with uow_factory() as uow:
        await uow.users.set_role(u.id, UserRole.ADMIN)
        await uow.commit()
    async with uow_factory() as uow:
        assert (await uow.users.get(u.id)).role == UserRole.ADMIN  # type: ignore[union-attr]


async def test_deleting_a_player_takes_their_games_tokens_invites_and_spend(
    uow_factory: UnitOfWorkFactory,
) -> None:
    owner, g = await setup_game(uow_factory)
    other = user("other")
    async with uow_factory() as uow:
        await uow.users.add(other)
        await uow.tokens.add(
            AuthToken(id=uuid4(), user_id=owner.id, token_hash="t", created_at=T0, last_used_at=T0)
        )
        await uow.invites.add(invite(owner.id, "made"))
        used = invite(other.id, "used")
        await uow.invites.add(used)
        await uow.invites.mark_used(used.id, owner.id, T0)
        await uow.usage.add(spend(owner.id, "0.50", 0))
        await uow.commit()
    async with uow_factory() as uow:
        await uow.users.delete(owner.id)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.users.get(owner.id) is None
        assert await uow.games.get(g.id) is None
        assert await uow.tokens.by_hash("t") is None
        assert await uow.invites.by_hash("made") is None
        kept = await uow.invites.by_hash("used")  # someone else's invite stays, unlinked
        assert kept is not None and kept.used_by is None
        assert await uow.usage.spent_all(at(-1)) == Decimal("0")
        assert await uow.users.get(other.id) is not None


async def test_someone_in_the_audit_log_cant_be_deleted(uow_factory: UnitOfWorkFactory) -> None:
    root = user("root", UserRole.ADMIN)
    async with uow_factory() as uow:
        await uow.users.add(root)
        await uow.audit.add(
            AuditEntry(id=uuid4(), at=T0, admin_id=root.id, action="x", target="y", detail={})
        )
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(DomainError, match="audit log"):
            await uow.users.delete(root.id)


# --- games ------------------------------------------------------------------------------


async def test_games_are_counted_sorted_and_described_in_one_go(
    uow_factory: UnitOfWorkFactory,
) -> None:
    owner, first = await setup_game(uow_factory, minutes=0)
    _, second = await setup_game(uow_factory, minutes=10)
    async with uow_factory() as uow:
        await uow.party.add(first.id, sheet("hero", name="Mira Vale"), position=0, is_hero=True)
        await uow.party.add(second.id, sheet("hero", name="Hal"), position=0, is_hero=True)
        await uow.games.save_state(state(first.id, turn=7))
        await uow.games.set_status(second.id, GameStatus.ARCHIVED)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.games.count(None, None, "") == 2
        assert await uow.games.count(GameStatus.ARCHIVED, None, "") == 1
        assert await uow.games.count(None, owner.id, "drowned") == 1
        recent = await uow.games.search(None, None, "", 10, 0)
        assert [g.id for g in recent] == [second.id, first.id]
        oldest = await uow.games.search(None, None, "", 10, 0, sort="oldest")
        assert [g.id for g in oldest] == [first.id, second.id]
        facts = await uow.games.facts([first.id, second.id, uuid4()])
        assert facts == {
            first.id: GameFacts(owner=owner.username, hero="Mira Vale", turn=7),
            second.id: GameFacts(owner="owner10", hero="Hal", turn=0),
        }
        assert await uow.games.facts([]) == {}


async def test_active_owners_counts_players_who_played_since(
    uow_factory: UnitOfWorkFactory,
) -> None:
    await setup_game(uow_factory, minutes=0)
    owner, g = await setup_game(uow_factory, minutes=30)
    async with uow_factory() as uow:
        second = game(owner.id, await uow.packs.get_version(g.pack_version_id), minutes=40)  # type: ignore[arg-type]
        await uow.games.add(second, state(second.id))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.games.active_owners(at(20)) == 1
        assert await uow.games.active_owners(at(-5)) == 2


# --- spend ------------------------------------------------------------------------------


def spend(user_id: Any, cost: str, minutes: int) -> UsageRecord:
    return UsageRecord(
        id=uuid4(),
        user_id=user_id,
        game_id=None,
        role="decide",
        provider="x",
        model="m",
        usage=LLMUsage(input_tokens=1, output_tokens=1),
        cost_usd=Decimal(cost),
        created_at=T0 + timedelta(minutes=minutes),
    )


async def test_spend_by_user_by_day_and_the_top_spenders(uow_factory: UnitOfWorkFactory) -> None:
    a, b, c = user("ann"), user("ben"), user("cat")
    day = 24 * 60
    async with uow_factory() as uow:
        for u in (a, b, c):
            await uow.users.add(u)
        for record in (
            spend(a.id, "0.10", 0),
            spend(a.id, "0.20", 60),
            spend(b.id, "0.50", day),
            spend(a.id, "9.00", -day),  # before `since`
        ):
            await uow.usage.add(record)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.usage.spent_by_user([a.id, b.id, c.id], T0) == {
            a.id: Decimal("0.30"),
            b.id: Decimal("0.50"),
        }
        assert await uow.usage.daily(T0) == {
            T0.date(): Decimal("0.30"),
            T0.date() + timedelta(days=1): Decimal("0.50"),
        }
        assert await uow.usage.daily(T0, user_id=b.id) == {
            T0.date() + timedelta(days=1): Decimal("0.50")
        }
        assert await uow.usage.top_users(T0, 1) == [(b.id, Decimal("0.50"))]
        assert await uow.usage.top_users(T0 - timedelta(days=2), 5) == [
            (a.id, Decimal("9.30")),
            (b.id, Decimal("0.50")),
        ]


# --- invites ----------------------------------------------------------------------------


def invite(created_by: Any, code_hash: str, *, expires: int = 60) -> Invite:
    return Invite(
        id=uuid4(),
        code_hash=code_hash,
        role=UserRole.PLAYER,
        created_by=created_by,
        created_at=T0,
        expires_at=at(expires),
    )


async def test_open_invites_are_listed_and_revoked(uow_factory: UnitOfWorkFactory) -> None:
    root, mira = user("root", UserRole.ADMIN), user("mira")
    fresh, stale, used = invite(root.id, "a"), invite(root.id, "b", expires=5), invite(root.id, "c")
    async with uow_factory() as uow:
        await uow.users.add(root)
        await uow.users.add(mira)
        for i in (fresh, stale, used):
            await uow.invites.add(i)
        await uow.invites.mark_used(used.id, mira.id, T0)
        await uow.commit()
    async with uow_factory() as uow:
        assert [i.id for i in await uow.invites.open(at(10))] == [fresh.id]
        assert await uow.invites.revoke(fresh.id) is True
        assert await uow.invites.revoke(used.id) is False  # a used one is history
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.invites.open(at(10)) == []
        assert await uow.invites.by_hash("c") is not None


# --- jobs and the audit log --------------------------------------------------------------


async def test_jobs_are_listed_counted_requeued_and_removed(uow_factory: UnitOfWorkFactory) -> None:
    for kind, key in (("picture", "pack/p/item/a"), ("picture", "pack/p/item/b"), ("recap", "r")):
        async with uow_factory() as uow:  # one at a time: each is created a little later
            await uow.jobs.enqueue(kind, None, key, {}, at(0))  # type: ignore[arg-type]
            await uow.commit()
    async with uow_factory() as uow:
        job = await uow.jobs.claim(at(5), at(0), kinds={"picture"})
        assert job is not None
        await uow.jobs.give_up(job.id, "boom", at(6))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.jobs.count(None, None) == 3
        assert await uow.jobs.count("failed", None) == 1
        assert await uow.jobs.count("queued", "picture") == 1
        failed = await uow.jobs.page("failed", None, 10, 0)
        assert [j.key for j in failed] == ["pack/p/item/a"]
        newest_first = await uow.jobs.page(None, None, 10, 0)
        assert [j.key for j in newest_first] == ["r", "pack/p/item/b", "pack/p/item/a"]
        assert await uow.jobs.requeue(job.id, at(7)) is True
        queued = [j for j in await uow.jobs.page("queued", "picture", 1, 0)]
        assert len(queued) == 1
        assert await uow.jobs.remove(queued[0].id) is True
        await uow.commit()
    async with uow_factory() as uow:
        again = await uow.jobs.get(job.id)
        assert again is not None and again.status == "queued" and again.attempts == 0
        assert again.run_after == at(7)
        assert await uow.jobs.requeue(job.id, at(8)) is False  # only a failed one
        assert await uow.jobs.count(None, None) == 2


async def test_the_audit_log_is_counted(uow_factory: UnitOfWorkFactory) -> None:
    root = user("root", UserRole.ADMIN)
    async with uow_factory() as uow:
        await uow.users.add(root)
        for i in range(3):
            await uow.audit.add(
                AuditEntry(
                    id=uuid4(), at=at(i), admin_id=root.id, action="x", target="y", detail={}
                )
            )
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.audit.count() == 3
