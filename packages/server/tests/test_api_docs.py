"""The generated API docs are for development: production doesn't publish them."""

import pytest
from api_helpers import client, memory_app


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
async def test_production_publishes_no_api_docs(path: str) -> None:
    app = memory_app(environment="prod", admin_password="a long enough admin password")
    async with client(app.app) as c:
        assert (await c.get(f"http://test{path}")).status_code == 404


async def test_development_keeps_them() -> None:
    async with client(memory_app().app) as c:
        assert (await c.get("http://test/openapi.json")).status_code == 200
