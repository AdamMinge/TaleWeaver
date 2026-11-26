"""`taleweaver-server`: load settings, migrate the database, then serve the API."""

import sys

import uvicorn

from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.adapters.db.migrate import migrate
from taleweaver_server.config import SettingsError, load_settings

from .api.app import create_app

EXIT_BAD_SETTINGS = 2


def main() -> None:
    try:
        settings = load_settings()
    except SettingsError as e:
        print(f"taleweaver-server: {e}", file=sys.stderr)
        sys.exit(EXIT_BAD_SETTINGS)
    migrate(settings.database_url)
    app = create_app(settings, create_db_engine(settings.database_url))
    uvicorn.run(app, host=settings.host, port=settings.port)
