"""The admin pages over HTTP: who gets in, the session cookie, CSRF, and the dashboard."""

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from api_helpers import PASSWORD, MemoryApp, memory_app
from fakes import memory_uow_factory
from starlette.testclient import TestClient
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import User, UserRole


@dataclass
class Site:
    m: MemoryApp
    admin: User
    client: TestClient

    def login(self, username: str = "root", password: str = PASSWORD) -> Any:
        return self.client.post(
            "/admin/login",
            data={"username": username, "password": password},
            follow_redirects=False,
        )

    def csrf(self, path: str = "/admin") -> str:
        page = self.client.get(path).text
        found = re.search(r'name="csrf" value="([0-9a-f]+)"', page)
        assert found, page[:500]
        return found.group(1)


def site(**settings: Any) -> Site:
    m = memory_app(**settings)
    admin = asyncio.run(m.add_user("root", role=UserRole.ADMIN))
    asyncio.run(m.add_user("mira"))
    return Site(m, admin, TestClient(m.app, base_url="http://testserver"))


def test_login_sets_a_strict_http_only_cookie() -> None:
    s = site()
    wrong = s.login(password="not the password at all")
    assert wrong.status_code == 200 and "Wrong username or password." in wrong.text
    ok = s.login()
    assert ok.status_code == 303 and ok.headers["location"] == "/admin"
    cookie = ok.headers["set-cookie"]
    assert cookie.startswith("tw_admin=") and "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    assert "Path=/admin" in cookie and "Secure" not in cookie
    assert s.client.get("/admin").status_code == 200


def test_prod_cookie_is_secure() -> None:
    s = site(environment="prod", admin_password="a long enough admin password")
    assert "Secure" in s.login().headers["set-cookie"]


def test_pages_redirect_without_a_session() -> None:
    s = site()
    page = s.client.get("/admin", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/admin/login"
    s.client.cookies.set("tw_admin", "made-up", path="/admin")
    again = s.client.get("/admin", follow_redirects=False)
    assert again.status_code == 303
    assert s.client.get("/admin/login").status_code == 200


def test_players_and_disabled_admins_are_refused() -> None:
    s = site()
    player = s.login("mira")
    assert player.status_code == 200 and "Admins only." in player.text
    assert "tw_admin" not in player.headers.get("set-cookie", "")
    s.login()

    async def disable() -> None:
        async with memory_uow_factory(s.m.store)() as uow:
            await uow.users.save(s.admin.model_copy(update={"disabled": True}))
            await uow.commit()

    asyncio.run(disable())
    assert s.client.get("/admin", follow_redirects=False).status_code == 303


def test_a_header_token_is_not_a_session() -> None:
    s = site()

    async def token() -> str:
        _, raw = await s.m.services.login.execute("root", PASSWORD)
        return raw

    raw = asyncio.run(token())
    page = s.client.get(
        "/admin", headers={"Authorization": f"Bearer {raw}"}, follow_redirects=False
    )
    assert page.status_code == 303


def test_logout_revokes_the_token() -> None:
    s = site()
    s.login()
    raw = s.client.cookies.get("tw_admin")
    out = s.client.post("/admin/logout", data={"csrf": s.csrf()}, follow_redirects=False)
    assert out.status_code == 303 and out.headers["location"] == "/admin/login"
    s.client.cookies.set("tw_admin", raw or "", path="/admin")
    assert s.client.get("/admin", follow_redirects=False).status_code == 303


def test_post_without_csrf_is_refused() -> None:
    s = site()
    s.login()
    missing = s.client.post("/admin/logout", data={}, follow_redirects=False)
    assert missing.status_code == 403 and "The form expired" in missing.text
    wrong = s.client.post("/admin/logout", data={"csrf": "0" * 64}, follow_redirects=False)
    assert wrong.status_code == 403
    assert s.client.get("/admin").status_code == 200  # still signed in


def test_dashboard_shows_spend_jobs_and_games_escaped() -> None:
    s = site()

    async def a_game() -> None:
        await s.m.publish_base_pack()
        owner = next(u for u in await _users(s) if u.username == "mira")
        await s.m.services.create_game.execute(
            NewGame(
                owner_id=owner.id,
                pack_id="base",
                archetype_id="soldier",
                hero_name="Mira",
                title="<script>x",
            )
        )

    asyncio.run(a_game())
    s.login()
    page = s.client.get("/admin").text
    assert "&lt;script&gt;x" in page and "<script>x" not in page
    assert "Today" in page and "$0.00" in page and "queued" in page
    assert 'name="csrf"' in page and "Sign out" in page


async def _users(s: Site) -> list[User]:
    async with memory_uow_factory(s.m.store)() as uow:
        return await uow.users.list()
