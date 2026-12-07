"""The web client: its built files (TALEWEAVER_WEB_DIR) served at /, with strict headers.

Every page of the app answers the same index.html (the app's router reads the path);
Vite's hashed assets are cached for good. Without a build, / says how to make one.
"""

from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.types import Scope

WEB_PAGES = ("/", "/login", "/new", "/test")  # and /play/{game_id}
WEB_FILES = ("favicon.svg",)  # served from the build's root
WEB_HEADERS = {
    "Content-Security-Policy": (  # img-src blob: for pictures, fetched then shown as blobs
        "default-src 'self'; img-src 'self' data: blob:; connect-src 'self'; style-src 'self'; "
        "font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}
FOREVER = "public, max-age=31536000, immutable"
NOT_BUILT = (
    "TaleWeaver is running, but its web client isn't built.\n\n"
    "Build it with `npm ci && npm run build` in web/, then point TALEWEAVER_WEB_DIR at "
    "web/dist (the Docker image does this for you).\n"
)


class _Assets(StaticFiles):
    """Hashed build files: a new build has new names, so they never change."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:  # noqa: PLR2004 - HTTP OK
            response.headers["Cache-Control"] = FOREVER
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def _built(web_dir: str) -> Path | None:
    if not web_dir:
        return None
    root = Path(web_dir)
    return root if (root / "index.html").is_file() else None


def _file(path: Path) -> Callable[[], Awaitable[Response]]:
    async def serve() -> Response:
        return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})

    return serve


def mount_web(app: FastAPI, web_dir: str) -> None:
    """Serve the app's pages and assets; mounted last, after the API and admin."""
    root = _built(web_dir)

    def index() -> Response:
        if root is None:
            return PlainTextResponse(NOT_BUILT)
        html = (root / "index.html").read_text(encoding="utf-8")  # a new build shows at once
        return HTMLResponse(html, headers={**WEB_HEADERS, "Cache-Control": "no-cache"})

    for path in WEB_PAGES:
        app.add_api_route(path, index, methods=["GET"], include_in_schema=False)

    async def play_page(game_id: str) -> Response:
        try:
            UUID(game_id)
        except ValueError:
            raise HTTPException(status_code=404) from None
        return index()

    app.add_api_route("/play/{game_id}", play_page, methods=["GET"], include_in_schema=False)
    if root is None:
        return
    for name in WEB_FILES:
        if (root / name).is_file():
            app.add_api_route(
                f"/{name}", _file(root / name), methods=["GET"], include_in_schema=False
            )
    if (root / "assets").is_dir():
        app.mount("/assets", _Assets(directory=root / "assets"), name="web-assets")
