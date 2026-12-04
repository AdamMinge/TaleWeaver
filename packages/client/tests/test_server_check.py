from typing import Any

import httpx
import pytest
from taleweaver_client.server_check import check_server, normalize_server_url
from taleweaver_protocol import PROTOCOL_VERSION


@pytest.mark.parametrize(
    ("raw", "url"),
    [
        ("example.com", "https://example.com"),
        ("example.com/", "https://example.com"),
        ("  http://localhost:8000/ ", "http://localhost:8000"),
        ("https://tw.example.com/base//", "https://tw.example.com/base"),
    ],
)
def test_normalize_server_url(raw: str, url: str) -> None:
    assert normalize_server_url(raw) == url


def serving(status: int, body: dict[str, Any]) -> httpx.MockTransport:
    return httpx.MockTransport(lambda req: httpx.Response(status, json=body))


HEALTH = {"status": "ok", "server_version": "0.1.0", "protocol_version": "1.0", "database": "ok"}


def test_compatible_server() -> None:
    c = check_server("tw.example", transport=serving(200, HEALTH))
    assert c.ok
    assert c.message == "Connected to TaleWeaver 0.1.0 (protocol 1.0, database ok)."


def test_degraded_server_is_still_reported() -> None:
    body = HEALTH | {"status": "degraded", "database": "unavailable"}
    c = check_server("tw.example", transport=serving(503, body))
    assert c.ok
    assert "database unavailable" in c.message


def test_newer_major_protocol_tells_player_to_update() -> None:
    c = check_server("tw.example", transport=serving(200, HEALTH | {"protocol_version": "2.0"}))
    assert not c.ok
    assert c.message == (
        f'Server speaks protocol 2.0, this client speaks {PROTOCOL_VERSION}. Run "taleweaver update".'
    )


def test_not_a_taleweaver_server() -> None:
    c = check_server("tw.example", transport=serving(200, {"hello": "world"}))
    assert not c.ok
    assert c.message.startswith("Cannot reach a TaleWeaver server at https://tw.example:")


def test_connection_refused() -> None:
    def refuse(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    c = check_server("tw.example", transport=httpx.MockTransport(refuse))
    assert not c.ok
    assert "refused" in c.message


@pytest.mark.parametrize("raw", ["host:abc", "https://[::1"])
def test_malformed_url_is_reported_not_raised(raw: str) -> None:
    c = check_server(raw, transport=serving(200, HEALTH))
    assert not c.ok
    assert c.message.startswith("Cannot reach a TaleWeaver server at ")


def test_newer_major_with_a_reshaped_body_still_says_update() -> None:
    body = {"protocol_version": "2.0", "status": "maintenance", "uptime": 5}
    c = check_server("tw.example", transport=serving(200, body))
    assert not c.ok
    assert c.message == (
        f'Server speaks protocol 2.0, this client speaks {PROTOCOL_VERSION}. Run "taleweaver update".'
    )


def test_ping_follows_a_redirect_to_https() -> None:
    def answer(req: httpx.Request) -> httpx.Response:
        if req.url.scheme == "http":
            return httpx.Response(308, headers={"location": str(req.url.copy_with(scheme="https"))})
        return httpx.Response(200, json=HEALTH)

    c = check_server("http://tw.example", transport=httpx.MockTransport(answer))
    assert c.ok, c.message


def test_the_check_reports_where_the_server_really_is() -> None:
    def answer(req: httpx.Request) -> httpx.Response:
        if req.url.scheme == "http":
            return httpx.Response(308, headers={"location": str(req.url.copy_with(scheme="https"))})
        return httpx.Response(200, json=HEALTH)

    c = check_server("http://tw.example/", transport=httpx.MockTransport(answer))
    assert c.ok and c.url == "https://tw.example"
    plain = check_server("http://localhost:8000", transport=serving(200, HEALTH))
    assert plain.ok and plain.url == "http://localhost:8000"
