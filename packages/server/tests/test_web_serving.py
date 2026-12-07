"""The web client served by the server: its pages, its assets, and their headers."""

from pathlib import Path

import httpx
import pytest
from api_helpers import memory_app

INDEX = "<!doctype html><title>TaleWeaver</title><div id=root></div>"
GAME = "7f3c2a1e-0000-4000-8000-000000000001"
PAGES = ["/", "/login", "/new", "/test", f"/play/{GAME}"]
CSP = (
    "default-src 'self'; img-src 'self' data: blob:; connect-src 'self'; style-src 'self'; "
    "font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text(INDEX)
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log('hi')")
    return tmp_path


def _client(web_dir: str) -> httpx.AsyncClient:
    app = memory_app(web_dir=web_dir).app
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.parametrize("path", PAGES)
async def test_every_page_is_the_app(web_dir: Path, path: str) -> None:
    async with _client(str(web_dir)) as c:
        r = await c.get(path)
    assert r.status_code == 200 and r.text == INDEX
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["content-security-policy"] == CSP
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "same-origin"


async def test_assets_are_cached_for_good(web_dir: Path) -> None:
    async with _client(str(web_dir)) as c:
        r = await c.get("/assets/app-abc123.js")
        missing = await c.get("/assets/nope.js")
    assert r.status_code == 200 and "console.log" in r.text
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert missing.status_code == 404


async def test_a_play_page_needs_a_game_id(web_dir: Path) -> None:
    async with _client(str(web_dir)) as c:
        assert (await c.get("/play/not-a-uuid")).status_code == 404
        assert (await c.get("/elsewhere")).status_code == 404


async def test_the_api_and_admin_are_untouched(web_dir: Path) -> None:
    async with _client(str(web_dir)) as c:
        health = await c.get("/api/v1/health")
        admin = await c.get("/admin/login")
    assert health.headers["content-type"].startswith("application/json")
    assert "TaleWeaver" in admin.text and admin.text != INDEX


async def test_without_a_build_the_root_says_how_to_build_it(tmp_path: Path) -> None:
    for web in ("", str(tmp_path)):  # unset, or a directory without index.html
        async with _client(web) as c:
            r = await c.get("/")
        assert r.status_code == 200 and "npm run build" in r.text
