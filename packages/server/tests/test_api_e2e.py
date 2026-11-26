"""The whole account and game flow over HTTP, on Postgres with real argon2."""

import httpx
import pytest
from builders import FakeClock
from db_helpers import clean_engine
from taleweaver_server.adapters.db.unit_of_work import sql_uow_factory
from taleweaver_server.adapters.security import Argon2Hasher
from taleweaver_server.config import load_settings
from taleweaver_server.entrypoints.api.app import create_app
from taleweaver_server.entrypoints.bootstrap import install_builtin_packs
from taleweaver_server.entrypoints.wiring import build_services

pytestmark = pytest.mark.docker


async def test_full_flow_on_postgres(migrated_url: str) -> None:
    engine = await clean_engine(migrated_url)
    clock = FakeClock()
    settings = load_settings(database_url=migrated_url, token_secret="t" * 40, _env_file=None)
    services = build_services(settings, sql_uow_factory(engine), Argon2Hasher(), clock=clock)
    await install_builtin_packs(sql_uow_factory(engine), clock)
    assert await services.bootstrap_admin.execute("root", "a strong admin pw")
    app = create_app(settings, engine, services)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as c:
        token = (
            await c.post("/auth/login", json={"username": "root", "password": "a strong admin pw"})
        ).json()["token"]
        admin = {"Authorization": f"Bearer {token}"}
        code = (await c.post("/invites", json={}, headers=admin)).json()["code"]
        redeemed = await c.post(
            "/auth/redeem-invite",
            json={"code": code, "username": "mira", "password": "a long password"},
        )
        player = {"Authorization": f"Bearer {redeemed.json()['token']}"}
        archetypes = (await c.get("/packs/warhammer_fantasy/archetypes", headers=player)).json()
        created = await c.post(
            "/games",
            headers=player,
            json={
                "pack_id": "warhammer_fantasy",
                "archetype_id": archetypes[0]["id"],
                "hero_name": "Mira",
                "title": "Drowned Road",
            },
        )
        assert created.status_code == 201, created.text
        games = (await c.get("/games", headers=player)).json()
    await engine.dispose()
    assert [g["title"] for g in games] == ["Drowned Road"]
