"""`taleweaver-server`: load settings, migrate the database, then serve the API."""

import asyncio
import sys

import uvicorn

from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.adapters.db.migrate import migrate
from taleweaver_server.adapters.db.unit_of_work import sql_uow_factory
from taleweaver_server.config import SettingsError, load_settings

from .api.app import create_app
from .bootstrap import install_builtin_packs, utc_now

EXIT_BAD_SETTINGS = 2


def main() -> None:
    try:
        settings = load_settings()
    except SettingsError as e:
        print(f"taleweaver-server: {e}", file=sys.stderr)
        sys.exit(EXIT_BAD_SETTINGS)
    migrate(settings.database_url)
    asyncio.run(_install_packs(settings.database_url))
    app = create_app(settings, create_db_engine(settings.database_url))
    uvicorn.run(app, host=settings.host, port=settings.port)


async def _install_packs(database_url: str) -> None:
    engine = create_db_engine(database_url)
    try:
        for result in await install_builtin_packs(sql_uow_factory(engine), utc_now):
            v, status = result.version, "new" if result.created else "unchanged"
            print(f"pack {v.pack_id}: revision {v.revision} ({status})")
    finally:
        await engine.dispose()
