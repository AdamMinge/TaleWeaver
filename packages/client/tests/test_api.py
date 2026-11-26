from typing import Any

import httpx
import pytest
from taleweaver_client.api import ApiClient, ApiError


def answering(
    status: int,
    body: Any = None,
    *,
    text: str | None = None,
    seen: list[httpx.Request] | None = None,
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if text is not None:
            return httpx.Response(status, text=text)
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler)


async def test_error_response_becomes_api_error() -> None:
    body = {"code": "unauthorized", "message": "wrong username or password", "details": []}
    async with ApiClient("tw.example", transport=answering(401, body)) as api:
        with pytest.raises(ApiError) as e:
            await api.login("mira", "nope")
    assert (e.value.status, e.value.code, str(e.value)) == (
        401,
        "unauthorized",
        "wrong username or password",
    )


@pytest.mark.parametrize(
    ("status", "body", "text"),
    [
        (502, None, "<html>Bad Gateway</html>"),
        (404, {"detail": "Not Found"}, None),
        (500, None, ""),
    ],
)
async def test_html_502_and_detail_bodies_are_readable(
    status: int, body: Any, text: str | None
) -> None:
    async with ApiClient("tw.example", transport=answering(status, body, text=text)) as api:
        with pytest.raises(ApiError) as e:
            await api.games()
    assert (e.value.status, e.value.code, str(e.value)) == (
        status,
        "http_error",
        f"The server answered {status}.",
    )


async def test_unreachable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    async with ApiClient("tw.example", transport=httpx.MockTransport(refuse)) as api:
        with pytest.raises(ApiError) as e:
            await api.packs()
    assert (e.value.status, e.value.code, str(e.value)) == (
        None,
        "unreachable",
        "Cannot reach https://tw.example.",
    )


async def test_bad_success_body() -> None:
    async with ApiClient("tw.example", transport=answering(200, {"hello": "world"})) as api:
        with pytest.raises(ApiError) as e:
            await api.me()
    assert e.value.code == "bad_response"


async def test_bearer_header_and_paths() -> None:
    seen: list[httpx.Request] = []
    async with ApiClient(
        "http://localhost:8000/", "tok", transport=answering(200, [], seen=seen)
    ) as api:
        assert await api.games() == []
        assert await api.with_token("other").packs() == []
    assert [str(r.url) for r in seen] == [
        "http://localhost:8000/api/v1/games",
        "http://localhost:8000/api/v1/packs",
    ]
    assert [r.headers["authorization"] for r in seen] == ["Bearer tok", "Bearer other"]
