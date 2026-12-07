"""The browser's login: an HttpOnly cookie, the X-TaleWeaver header, and the play socket."""

import asyncio
from uuid import UUID

import httpx
import pytest
from api_helpers import PASSWORD, MemoryApp, client, memory_app
from play_ws_helpers import hello
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from taleweaver_protocol import CLOSE_UNAUTHORIZED, ErrorMessage, Welcome
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import UserRole

WEB = {"X-TaleWeaver": "web"}
CREDENTIALS = {"username": "mira", "password": PASSWORD}


async def _session(c: httpx.AsyncClient) -> httpx.Response:
    r = await c.post("/auth/session", json=CREDENTIALS)
    assert r.status_code == 200, r.text
    return r


async def test_session_login_sets_a_strict_http_only_cookie() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        r = await _session(c)
    assert r.json()["username"] == "mira" and "token" not in r.json()
    cookie = r.headers["set-cookie"].lower()
    assert cookie.startswith("tw_session=")
    for part in ("httponly", "samesite=strict", "path=/api/v1", "max-age=2592000"):
        assert part in cookie
    assert "secure" not in cookie  # plain http in development


async def test_the_cookie_is_secure_over_https() -> None:
    m = memory_app()
    await m.add_user()
    transport = httpx.ASGITransport(app=m.app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test/api/v1") as c:
        r = await _session(c)
    assert "secure" in r.headers["set-cookie"].lower()


async def test_the_cookie_is_secure_in_prod() -> None:
    m = memory_app(environment="prod", admin_password="a long admin password")
    await m.add_user()
    async with client(m.app) as c:
        r = await _session(c)
    assert "secure" in r.headers["set-cookie"].lower()


async def test_a_bad_password_sets_no_cookie() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        r = await c.post("/auth/session", json={"username": "mira", "password": "nope nope"})
    assert r.status_code == 401 and "set-cookie" not in r.headers


async def test_the_cookie_needs_the_web_header() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        await _session(c)
        bare = await c.get("/me")
        assert bare.status_code == 401 and bare.json()["code"] == "unauthorized"
        assert (await c.get("/me", headers=WEB)).status_code == 200
        assert (await c.get("/games", headers=WEB)).status_code == 200


async def test_bearer_tokens_still_work() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        token = (await c.post("/auth/login", json=CREDENTIALS)).json()["token"]
        me = await c.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200


async def test_session_logout_deletes_the_token_and_the_cookie() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        r = await _session(c)
        token = r.cookies["tw_session"]
        out = await c.delete("/auth/session", headers=WEB)
        assert out.status_code == 204
        assert "max-age=0" in out.headers["set-cookie"].lower()
        again = await c.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert again.status_code == 401


async def test_logout_without_a_session_is_fine() -> None:
    m = memory_app()
    async with client(m.app) as c:
        assert (await c.delete("/auth/session", headers=WEB)).status_code == 204


async def test_redeem_sets_the_cookie() -> None:
    m = memory_app()
    await m.add_user("root", role=UserRole.ADMIN)
    async with client(m.app) as c:
        token = (await c.post("/auth/login", json={**CREDENTIALS, "username": "root"})).json()
        admin = {"Authorization": f"Bearer {token['token']}"}
        code = (await c.post("/invites", json={}, headers=admin)).json()["code"]
        r = await c.post(
            "/auth/session/redeem",
            json={"code": code, "username": "newbie", "password": "a long password"},
        )
        assert r.status_code == 201 and r.json()["username"] == "newbie"
        assert "tw_session=" in r.headers["set-cookie"]
        me = await c.get("/me", headers=WEB)
    assert me.json()["username"] == "newbie"


# --- the play socket ----------------------------------------------------------------


async def _game(m: MemoryApp) -> tuple[UUID, str]:
    owner = await m.add_user()
    await m.publish_base_pack()
    game_id = await m.services.create_game.execute(
        NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
        )
    )
    _, token = await m.services.login.execute("mira", PASSWORD)
    return game_id, token


@pytest.fixture
def game() -> tuple[MemoryApp, UUID, str]:
    m = memory_app()
    game_id, token = asyncio.run(_game(m))
    return m, game_id, token


def _connect(m: MemoryApp, game_id: UUID, token: str, headers: dict[str, str]) -> object:
    test_client = TestClient(m.app)  # its sockets say Host: testserver
    return test_client, test_client.websocket_connect(
        f"/api/v1/games/{game_id}/play", headers={"Cookie": f"tw_session={token}", **headers}
    )


def test_ws_with_the_cookie_and_the_same_origin_plays(game: tuple[MemoryApp, UUID, str]) -> None:
    m, game_id, token = game
    test_client, connecting = _connect(m, game_id, token, {"Origin": "http://testserver"})
    with test_client, connecting as ws:  # type: ignore[attr-defined]
        assert isinstance(hello(ws), Welcome)


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://evil.example"},
        {"Origin": "http://testserver:9999"},
        {"Origin": "null"},
        {},
    ],
)
def test_ws_with_the_cookie_and_a_foreign_or_missing_origin_is_refused(
    game: tuple[MemoryApp, UUID, str], headers: dict[str, str]
) -> None:
    m, game_id, token = game
    test_client, connecting = _connect(m, game_id, token, headers)
    with test_client, connecting as ws:  # type: ignore[attr-defined]
        refused = ws.receive_json()
        assert ErrorMessage.model_validate(refused).code == "unauthorized"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == CLOSE_UNAUTHORIZED
