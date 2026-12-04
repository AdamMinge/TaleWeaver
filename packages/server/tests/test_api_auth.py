from api_helpers import PASSWORD, client, login, memory_app
from taleweaver_server.domain.models import UserRole


async def test_login_me_and_logout() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        auth = await login(c)
        me = await c.get("/me", headers=auth)
        assert me.status_code == 200
        assert me.json()["username"] == "mira" and me.json()["role"] == "player"
        assert (await c.post("/auth/logout", headers=auth)).status_code == 204
        after = await c.get("/me", headers=auth)
        assert after.status_code == 401
        assert after.json() == {"code": "unauthorized", "message": "not logged in", "details": []}


async def test_missing_or_malformed_authorization_is_401() -> None:
    m = memory_app()
    async with client(m.app) as c:
        assert (await c.get("/me")).status_code == 401
        assert (await c.get("/me", headers={"Authorization": "Basic abc"})).status_code == 401


async def test_wrong_password_and_unknown_user_answer_identically() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        wrong = await c.post("/auth/login", json={"username": "mira", "password": "nope nope nope"})
        unknown = await c.post("/auth/login", json={"username": "nobody", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_six_bad_logins_give_429() -> None:
    m = memory_app()
    await m.add_user()
    async with client(m.app) as c:
        for _ in range(5):
            await c.post("/auth/login", json={"username": "mira", "password": "nope nope nope"})
        r = await c.post("/auth/login", json={"username": "mira", "password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["code"] == "too_many_attempts"


async def test_invite_flow_through_the_api() -> None:
    m = memory_app()
    await m.add_user("root", role=UserRole.ADMIN)
    await m.add_user("mira")
    async with client(m.app) as c:
        admin = await login(c, "root")
        created = await c.post("/invites", json={}, headers=admin)
        assert created.status_code == 201
        code = created.json()["code"]
        redeemed = await c.post(
            "/auth/redeem-invite",
            json={"code": code, "username": "newbie", "password": "a long password"},
        )
        assert redeemed.status_code == 201
        assert redeemed.json()["user"]["username"] == "newbie"
        player = await login(c, "mira")
        forbidden = await c.post("/invites", json={}, headers=player)
        assert forbidden.status_code == 403 and forbidden.json()["code"] == "forbidden"


async def test_validation_errors_use_the_error_format() -> None:
    m = memory_app()
    async with client(m.app) as c:
        r = await c.post("/auth/login", json={"username": "mira"})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "invalid_request"
    assert any(d.startswith("body.password") for d in body["details"])


async def test_oversized_login_fields_are_rejected_before_any_work() -> None:
    m = memory_app()
    async with client(m.app) as c:
        huge = await c.post("/auth/login", json={"username": "x" * 100_000, "password": PASSWORD})
        long = await c.post("/auth/login", json={"username": "x" * 10_000, "password": PASSWORD})
    assert huge.status_code == 413  # past the body limit: refused before the app reads it
    assert long.status_code == 422  # under it: the field's own length check
