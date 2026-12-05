"""Request bodies are capped before the app reads them: 64 KB, 6 MB for a pack upload."""

import io
import zipfile
from collections.abc import Iterator

from admin_web_helpers import site
from api_helpers import memory_app
from starlette.testclient import TestClient

BIG = 70 * 1024


def chunks(total: int, size: int = 8192) -> Iterator[bytes]:
    sent = 0
    while sent < total:
        yield b"x" * min(size, total - sent)
        sent += size


def test_a_declared_oversize_body_is_413_before_the_app() -> None:
    client = TestClient(memory_app().app)
    got = client.post(
        "/api/v1/auth/login",
        content=b"{" + b" " * BIG + b"}",
        headers={"content-type": "application/json"},
    )
    assert got.status_code == 413
    assert got.json()["code"] == "too_large" and got.json()["message"] == "Request too large."


def test_a_chunked_body_is_cut_off_at_the_limit() -> None:
    client = TestClient(memory_app().app)
    got = client.post(
        "/api/v1/auth/login", content=chunks(BIG), headers={"content-type": "application/json"}
    )
    assert got.status_code == 413


def test_admin_413_is_plain_text() -> None:
    client = TestClient(memory_app().app)
    got = client.post(
        "/admin/login",
        content=b"x" * BIG,
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert got.status_code == 413 and got.text == "Request too large."


def test_small_bodies_still_work() -> None:
    client = TestClient(memory_app().app)
    got = client.post(
        "/api/v1/auth/login", json={"username": "nobody", "password": "wrong-password"}
    )
    assert got.status_code == 401


def test_the_pack_upload_takes_up_to_6_mb() -> None:
    s = site()
    s.login()
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_STORED) as z:
        z.writestr("pack.yml", "x" * (5 * 1024 * 1024 + 500_000))
    got = s.client.post(
        "/admin/packs/upload",
        data={"csrf": s.csrf("/admin/packs")},
        files={"file": ("big.zip", data.getvalue(), "application/zip")},
        follow_redirects=False,
    )
    assert got.status_code == 303
    assert "The zip is too large (more than 5 MB)." in s.client.get(got.headers["location"]).text
    seven = s.client.post(
        "/admin/packs/upload",
        data={"csrf": s.csrf("/admin/packs")},
        files={"file": ("huge.zip", b"x" * (7 * 1024 * 1024), "application/zip")},
        follow_redirects=False,
    )
    assert seven.status_code == 413


def test_websockets_are_untouched() -> None:
    from taleweaver_protocol import PROTOCOL_VERSION, Hello

    client = TestClient(memory_app().app)
    with client.websocket_connect("/api/v1/games/00000000-0000-0000-0000-000000000001/play") as ws:
        ws.send_text(Hello(protocol_version=PROTOCOL_VERSION).model_dump_json())
        ws.receive_text()  # refused (no login), but by the app, not the limit
