"""The FastAPI app factory: the only place routers are mounted and collaborators attached."""

from fastapi import FastAPI

from taleweaver_server import __version__
from taleweaver_server.adapters.db.engine import AsyncEngine
from taleweaver_server.application.play import PlayCommands
from taleweaver_server.config import Settings
from taleweaver_server.entrypoints.wiring import Services

from . import auth, catalog, games, health, play
from .errors import install_error_handlers
from .sessions import PlaySessions

API_PREFIX = "/api/v1"


def create_app(settings: Settings, engine: AsyncEngine, services: Services) -> FastAPI:
    app = FastAPI(title="TaleWeaver", version=__version__)
    app.state.settings = settings
    app.state.engine = engine
    app.state.services = services
    app.state.sessions = PlaySessions()
    app.state.play_commands = PlayCommands(services.load_world, services.cost_report)
    for module in (health, auth, catalog, games, play):
        app.include_router(module.router, prefix=API_PREFIX)
    install_error_handlers(app)
    return app
