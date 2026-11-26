import httpx
import pytest
from fakes import PlainHasher, memory_uow_factory
from taleweaver_protocol import PROTOCOL_VERSION, HealthResponse
from taleweaver_server import __version__
from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.config import load_settings
from taleweaver_server.entrypoints.api.app import create_app
from taleweaver_server.entrypoints.wiring import build_services


async def get_health(url: str) -> httpx.Response:
    engine = create_db_engine(url)
    settings = load_settings(database_url=url, token_secret="t" * 40)
    app = create_app(
        settings, engine, build_services(settings, memory_uow_factory(), PlainHasher())
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        r = await c.get("/api/v1/health")
    await engine.dispose()
    return r


@pytest.mark.docker
async def test_health_ok_when_database_is_up(pg_url: str) -> None:
    r = await get_health(pg_url)
    assert r.status_code == 200
    assert HealthResponse.model_validate(r.json()) == HealthResponse(
        status="ok", server_version=__version__, protocol_version=PROTOCOL_VERSION, database="ok"
    )


async def test_health_503_when_database_is_down() -> None:
    r = await get_health("postgresql+asyncpg://u:p@127.0.0.1:1/none")
    assert r.status_code == 503
    body = HealthResponse.model_validate(r.json())
    assert (body.status, body.database) == ("degraded", "unavailable")
