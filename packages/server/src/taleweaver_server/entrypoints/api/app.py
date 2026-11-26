"""The FastAPI app factory: the only place routers are mounted and collaborators attached."""

from fastapi import FastAPI

from taleweaver_server import __version__
from taleweaver_server.adapters.db.engine import AsyncEngine
from taleweaver_server.config import Settings

from . import health

API_PREFIX = "/api/v1"


def create_app(settings: Settings, engine: AsyncEngine) -> FastAPI:
    app = FastAPI(title="TaleWeaver", version=__version__)
    app.state.settings = settings
    app.state.engine = engine
    app.include_router(health.router, prefix=API_PREFIX)
    return app
