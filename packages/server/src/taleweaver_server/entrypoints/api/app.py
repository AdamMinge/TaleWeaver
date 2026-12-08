"""The FastAPI app factory: the only place routers are mounted and collaborators attached."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from taleweaver_server import __version__
from taleweaver_server.adapters.db.engine import AsyncEngine
from taleweaver_server.config import Settings
from taleweaver_server.entrypoints.wiring import Services

from ..admin import routes as admin_routes
from ..admin.session import COOKIE, LOGIN, PATH, BadCsrfError, NotAdminError, NotSignedInError
from ..tasks import stop
from ..web import mount_web
from . import auth, catalog, games, health, pictures, play, sandbox
from .errors import install_error_handlers
from .limits import BodyLimit
from .sessions import PlaySessions

API_PREFIX = "/api/v1"
EXPIRED = "The form expired — reload the page."


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Warm the embedding model in the background, so no turn waits for it to load, and
    keep the server settings fresh while the app runs."""
    services = app.state.services
    embedder = services.embedder
    warming = asyncio.create_task(embedder.warm()) if embedder is not None else None
    refreshing = asyncio.create_task(services.live.run())
    yield
    await stop(refreshing)
    await stop(warming)


def create_app(settings: Settings, engine: AsyncEngine, services: Services) -> FastAPI:
    dev = settings.environment != "prod"  # the generated API docs are for development
    app = FastAPI(
        title="TaleWeaver",
        version=__version__,
        lifespan=_lifespan,
        docs_url="/docs" if dev else None,
        redoc_url="/redoc" if dev else None,
        openapi_url="/openapi.json" if dev else None,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.services = services
    app.state.sessions = PlaySessions()
    app.state.play_commands = services.play_commands
    for module in (health, auth, catalog, games, pictures, play, sandbox):
        app.include_router(module.router, prefix=API_PREFIX)
    install_error_handlers(app)
    _mount_admin(app)
    mount_web(app, settings.web_dir)  # last: its pages never shadow the API or admin
    app.add_middleware(BodyLimit)  # added last: outermost, before anything reads a body
    return app


ADMIN_HEADERS = {
    "Cache-Control": "no-store",  # no admin page from the back button after signing out
    "X-Frame-Options": "DENY",
    # img-src data: for the form arrows and checks Tabler's stylesheet draws as data: SVGs
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def _mount_admin(app: FastAPI) -> None:
    app.include_router(admin_routes.router)  # already under /admin

    @app.middleware("http")
    async def harden(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        path = request.url.path
        if path == PATH or path.startswith(f"{PATH}/"):
            response.headers.update(ADMIN_HEADERS)
            if path.startswith(f"{PATH}/static/"):  # asked again, but a 304 while unchanged
                response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount(f"{PATH}/static", StaticFiles(directory=admin_routes.STATIC_DIR), name="admin-static")

    async def signed_out(request: Request, exc: Exception) -> RedirectResponse:
        response = RedirectResponse(LOGIN, status_code=303)
        response.delete_cookie(COOKIE, path=PATH)
        return response

    async def refused(request: Request, exc: Exception) -> HTMLResponse:
        message = admin_routes.ADMINS_ONLY if isinstance(exc, NotAdminError) else EXPIRED
        response = admin_routes.page(request, "forbidden.html", None, message=message)
        response.status_code = 403
        return response

    app.add_exception_handler(NotSignedInError, signed_out)
    app.add_exception_handler(NotAdminError, refused)
    app.add_exception_handler(BadCsrfError, refused)
