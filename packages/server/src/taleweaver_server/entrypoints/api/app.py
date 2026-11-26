"""The FastAPI app factory: the only place routers are mounted and collaborators attached."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from taleweaver_server import __version__
from taleweaver_server.adapters.db.engine import AsyncEngine
from taleweaver_server.config import Settings
from taleweaver_server.entrypoints.wiring import Services

from . import auth, catalog, games, health, play
from .errors import install_error_handlers
from .sessions import PlaySessions

API_PREFIX = "/api/v1"


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Warm the embedding model in the background, so no turn waits for it to load."""
    embedder = app.state.services.embedder
    warming = asyncio.create_task(embedder.warm()) if embedder is not None else None
    yield
    if warming is not None and not warming.done():
        warming.cancel()


def create_app(settings: Settings, engine: AsyncEngine, services: Services) -> FastAPI:
    app = FastAPI(title="TaleWeaver", version=__version__, lifespan=_lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.services = services
    app.state.sessions = PlaySessions()
    app.state.play_commands = services.play_commands
    for module in (health, auth, catalog, games, play):
        app.include_router(module.router, prefix=API_PREFIX)
    install_error_handlers(app)
    return app
