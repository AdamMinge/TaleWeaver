"""The admin's newer pages: paged and sorted lists, the spend charts, top spenders, roles,
deleting users, signing them out, open invites and the jobs page."""

import asyncio
import re
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from admin_web_helpers import Site, site
from api_helpers import PASSWORD
from fakes import memory_uow_factory
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.errors import UnauthorizedError
from taleweaver_server.domain.llm import LLMUsage
from taleweaver_server.domain.models import UsageRecord, User, UserRole


async def user_named(s: Site, username: str) -> User | None:
    async with memory_uow_factory(s.m.store)() as uow:
        return await uow.users.by_username(username)


async def add_game(s: Site, title: str = "Drowned Road", owner: str = "mira") -> str:
    if not s.m.store.data.versions:
        await s.m.publish_base_pack()
    found = await user_named(s, owner)
    assert found is not None
    game_id = await s.m.services.create_game.execute(
        NewGame(
            owner_id=found.id, pack_id="base", archetype_id="soldier", hero_name="Mira", title=title
        )
    )
    return str(game_id)


async def add_spend(s: Site, username: str, cost: str, days_ago: int = 0) -> None:
    found = await user_named(s, username)
    assert found is not None
    async with memory_uow_factory(s.m.store)() as uow:
        await uow.usage.add(
            UsageRecord(
                id=uuid4(),
                user_id=found.id,
                game_id=None,
                role="decide",
                provider="x",
                model="m",
                usage=LLMUsage(input_tokens=1, output_tokens=1),
                cost_usd=Decimal(cost),
                created_at=s.m.clock() - timedelta(days=days_ago),
            )
        )
        await uow.commit()


def signed_in() -> Site:
    s = site()
    s.login()
    return s


# --- lists --------------------------------------------------------------------------------


def test_the_users_list_is_searched_filtered_sorted_and_paged() -> None:
    s = signed_in()
    for i in range(30):
        asyncio.run(s.m.add_user(f"player{i:02}"))
    first = s.client.get("/admin/users").text
    assert "Page 1 of 2" in first and "1\N{EN DASH}25 of 32" in first
    following = re.search(r'href="([^"]*page=2[^"]*)"', first)
    assert following
    assert "player29" in s.client.get(following[1].replace("&amp;", "&")).text
    found = s.client.get("/admin/users?q=player07").text
    assert "player07" in found and "player08" not in found and "1\N{EN DASH}1 of 1" in found
    admins = s.client.get("/admin/users?role=admin").text
    assert "/admin/users/root" in admins and "/admin/users/mira" not in admins
    newest = s.client.get("/admin/users?sort=newest&role=player&page=2").text
    assert "Page 2 of 2" in newest and 'value="newest" selected' in newest
    kept = re.search(r'href="([^"]*page=1[^"]*)"', newest)
    assert kept and "sort=newest" in kept[1] and "role=player" in kept[1]
    assert s.client.get("/admin/users?sort=evil&role=god&page=x").status_code == 200


def test_the_games_list_is_sorted_and_paged() -> None:
    s = signed_in()
    for title in ("Bravo", "Alpha"):
        asyncio.run(add_game(s, title))
    page = s.client.get("/admin/games?sort=title").text
    assert page.index("Alpha") < page.index("Bravo") and "1\N{EN DASH}2 of 2" in page
    assert 'value="title" selected' in page


def test_the_audit_log_says_which_page() -> None:
    s = signed_in()
    s.post("/admin/users/mira/limits", daily="5", monthly="")
    assert "1\N{EN DASH}1 of 1" in s.client.get("/admin/audit").text


# --- the dashboard and a user's page ---------------------------------------------------------


def test_the_dashboard_has_a_chart_top_spenders_and_links() -> None:
    s = signed_in()
    game_id = asyncio.run(add_game(s))
    asyncio.run(add_spend(s, "mira", "0.75"))
    asyncio.run(add_spend(s, "mira", "0.25", days_ago=3))
    page = s.client.get("/admin").text
    assert page.count('class="tw-bar"') == 30 and "busiest day $0.75" in page
    assert "$1.00 in all" in page
    assert f'href="/admin/games/{game_id}"' in page
    assert 'href="/admin/users/mira"' in page and "$1.00" in page  # the month's top spender
    assert "Players today" in page and 'href="/admin/jobs?status=failed"' in page


def test_a_users_page_has_their_chart_and_game_links() -> None:
    s = signed_in()
    game_id = asyncio.run(add_game(s, "First"))
    asyncio.run(add_spend(s, "mira", "0.30"))
    page = s.client.get("/admin/users/mira").text
    assert page.count('class="tw-bar"') == 30 and f'href="/admin/games/{game_id}"' in page


# --- roles, signing out, deleting -----------------------------------------------------------


def test_a_role_is_changed_from_the_users_page() -> None:
    s = signed_in()
    done = s.post("/admin/users/mira/role", role="admin")
    assert done.status_code == 303 and done.headers["location"] == "/admin/users/mira"
    assert "mira is now an admin." in s.client.get(done.headers["location"]).text
    found = asyncio.run(user_named(s, "mira"))
    assert found is not None and found.role == UserRole.ADMIN
    own = s.post("/admin/users/root/role", role="player")
    assert "your own role" in s.client.get(own.headers["location"]).text


def test_signing_someone_out_everywhere() -> None:
    s = signed_in()
    _, token = asyncio.run(s.m.services.login.execute("mira", PASSWORD))
    done = s.post("/admin/users/mira/sign-out")
    assert "Signed out everywhere." in s.client.get(done.headers["location"]).text
    try:
        asyncio.run(s.m.services.authenticate.execute(token))
        raise AssertionError("the token still works")
    except UnauthorizedError:
        pass


def test_deleting_a_user_needs_their_name_typed() -> None:
    s = signed_in()
    asyncio.run(add_game(s))
    confirm = s.client.get("/admin/users/mira/delete").text
    assert "Delete mira" in confirm and 'name="confirm"' in confirm and "1 game" in confirm
    wrong = s.post("/admin/users/mira/delete", confirm="Mira")
    assert wrong.headers["location"] == "/admin/users/mira/delete"
    assert "Type their username" in s.client.get(wrong.headers["location"]).text
    gone = s.post("/admin/users/mira/delete", confirm="mira")
    assert gone.headers["location"] == "/admin/users"
    assert "Deleted mira." in s.client.get("/admin/users").text
    assert asyncio.run(user_named(s, "mira")) is None and not s.m.store.data.games
    yourself = s.post("/admin/users/root/delete", confirm="root")
    assert "delete yourself" in s.client.get(yourself.headers["location"]).text


# --- invites --------------------------------------------------------------------------------


def test_open_invites_are_listed_and_revoked() -> None:
    s = signed_in()
    s.post("/admin/invites", role="admin")
    page = s.client.get("/admin/invites").text
    revoke = re.search(r'action="(/admin/invites/[0-9a-f-]{36}/revoke)"', page)
    assert revoke and "root" in page and "admin" in page
    done = s.post(revoke[1])
    assert done.headers["location"] == "/admin/invites"
    assert "Invite revoked." in s.client.get("/admin/invites").text
    assert "No open invites." in s.client.get("/admin/invites").text
    again = s.post(revoke[1])
    assert "already used or gone" in s.client.get(again.headers["location"]).text


# --- jobs --------------------------------------------------------------------------------


def a_failed_job(s: Site) -> str:
    async def work() -> str:
        factory = memory_uow_factory(s.m.store)
        async with factory() as uow:
            await uow.jobs.enqueue("recap", None, "<b>key</b>", {}, s.m.clock())
            await uow.commit()
        async with factory() as uow:
            job = await uow.jobs.claim(s.m.clock(), s.m.clock(), kinds={"recap"})
            assert job is not None
            await uow.jobs.give_up(job.id, "<i>boom</i>", s.m.clock())
            await uow.commit()
        return str(job.id)

    return asyncio.run(work())


def test_the_jobs_page_filters_retries_and_cancels() -> None:
    s = signed_in()
    job_id = a_failed_job(s)
    page = s.client.get("/admin/jobs?status=failed").text
    assert "&lt;i&gt;boom&lt;/i&gt;" in page and "<i>boom" not in page
    assert "&lt;b&gt;key&lt;/b&gt;" in page and "Failed 1" in page.replace("\n", " ")
    retried = s.post(f"/admin/jobs/{job_id}/retry")
    assert retried.headers["location"] == "/admin/jobs"
    assert "Queued again." in s.client.get("/admin/jobs").text
    assert "No jobs." in s.client.get("/admin/jobs?status=failed").text
    cancelled = s.post(f"/admin/jobs/{job_id}/cancel")
    assert "Cancelled." in s.client.get(cancelled.headers["location"]).text
    assert "No jobs." in s.client.get("/admin/jobs?kind=recap").text
    nothing = s.post(f"/admin/jobs/{uuid4()}/cancel")
    assert "still waiting" in s.client.get(nothing.headers["location"]).text
    assert s.post("/admin/jobs/not-a-uuid/retry").status_code == 404
    assert s.client.get("/admin/jobs?status=evil&kind=evil&page=-3").status_code == 200


def test_the_sidebar_has_jobs_and_invites() -> None:
    s = signed_in()
    page = s.client.get("/admin/jobs").text
    assert 'href="/admin/jobs"' in page and 'href="/admin/invites"' in page
    assert re.search(r'nav-item active">\s*<a class="nav-link" href="/admin/jobs"', page)
