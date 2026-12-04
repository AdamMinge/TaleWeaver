"""The sandbox API: admins list and start test-mode scenarios."""

from api_helpers import client, login, memory_app
from pack_builders import FIGHT_ENTRIES
from taleweaver_server.domain.models import UserRole
from test_sandbox_play import Scenarios


async def app():  # type: ignore[no-untyped-def]
    m = memory_app(scenarios=Scenarios())
    await m.add_user("root", role=UserRole.ADMIN)
    await m.add_user("mira")
    await m.publish_base_pack(FIGHT_ENTRIES)
    return m


async def test_admin_lists_and_starts_a_scenario() -> None:
    m = await app()
    async with client(m.app) as c:
        auth = await login(c, "root")
        listed = await c.get("/sandbox/scenarios", headers=auth)
        assert listed.status_code == 200
        assert [(s["id"], s["opens"]) for s in listed.json()] == [
            ("boss", "fight"),
            ("shop", "shop"),
        ]
        started = await c.post("/sandbox/scenarios/shop", headers=auth)
        assert started.status_code == 201, started.text
        body = started.json()
        assert body["command"] == "/shop haske"
        assert body["game"]["sandbox"] is True and body["game"]["title"] == "Shop · potions"
        games = (await c.get("/games", headers=auth)).json()
    assert games == []  # test games stay out of the games list


async def test_players_get_403() -> None:
    m = await app()
    async with client(m.app) as c:
        auth = await login(c, "mira")
        assert (await c.get("/sandbox/scenarios", headers=auth)).status_code == 403
        refused = await c.post("/sandbox/scenarios/shop", headers=auth)
    assert refused.status_code == 403 and refused.json()["code"] == "forbidden"


async def test_an_unknown_scenario_is_404() -> None:
    m = await app()
    async with client(m.app) as c:
        auth = await login(c, "root")
        missing = await c.post("/sandbox/scenarios/nope", headers=auth)
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
