"""Request bodies are capped before the app reads them: a declared Content-Length over the
limit is refused at once, and a chunked body is cut off as soon as it passes the limit.
A pure ASGI middleware, outermost, so nothing (form parsing, multipart spooling) runs
first."""

import json
from collections.abc import Mapping
from typing import Any

from taleweaver_protocol import ErrorResponse

DEFAULT_LIMIT = 64 * 1024  # every JSON request the API takes fits (an action is 2 000 chars)
UPLOAD_LIMIT = 6 * 1024 * 1024  # the 5 MB pack zip, plus the form around it
LIMITS: Mapping[tuple[str, str], int] = {("POST", "/admin/packs/upload"): UPLOAD_LIMIT}
TOO_LARGE = "Request too large."

Scope = dict[str, Any]


class BodyLimit:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = LIMITS.get((scope["method"], scope["path"]), DEFAULT_LIMIT)
        declared = dict(scope.get("headers", [])).get(b"content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > limit):
            await _refuse(scope, send)
            return
        received = 0
        cut = False  # the body passed the limit: the app was told the client went away
        started = False

        async def limited_receive() -> Any:
            nonlocal received, cut
            if cut:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    cut = True
                    return {"type": "http.disconnect"}
            return message

        async def watched_send(message: Any) -> None:
            nonlocal started
            if cut and not started:
                return  # the app's answer to a cut-off body is replaced by the 413
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, watched_send)
        except Exception:
            if not cut:  # only the app's reaction to the cut is ours to swallow
                raise
        if cut and not started:
            await _refuse(scope, send)


async def _refuse(scope: Scope, send: Any) -> None:
    if scope["path"].startswith("/api/"):
        body = json.dumps(
            ErrorResponse(code="too_large", message=TOO_LARGE).model_dump(mode="json")
        )
        kind = b"application/json"
    else:
        body, kind = TOO_LARGE, b"text/plain; charset=utf-8"
    data = body.encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [(b"content-type", kind), (b"content-length", str(len(data)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": data})
