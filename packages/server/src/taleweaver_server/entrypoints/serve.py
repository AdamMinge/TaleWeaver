"""`taleweaver-server`: load settings, migrate the database, then serve the API."""

import asyncio
import logging
import sys
from typing import Any

import uvicorn

from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.adapters.db.migrate import migrate
from taleweaver_server.adapters.db.unit_of_work import sql_uow_factory
from taleweaver_server.adapters.security import Argon2Hasher
from taleweaver_server.application.accounts import BootstrapAdmin
from taleweaver_server.config import Settings, SettingsError, load_settings

from .api.app import create_app
from .bootstrap import choose_default_pack, install_builtin_packs, utc_now
from .wiring import build_embedder, build_images, build_llm, build_services

log = logging.getLogger(__name__)

EXIT_BAD_SETTINGS = 2


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    try:
        settings = load_settings()
    except SettingsError as e:
        print(f"taleweaver-server: {e}", file=sys.stderr)
        sys.exit(EXIT_BAD_SETTINGS)
    migrate(settings.database_url)
    asyncio.run(_startup(settings))
    engine = create_db_engine(settings.database_url)
    services = build_services(
        settings,
        sql_uow_factory(engine),
        Argon2Hasher(),
        llm=build_llm(settings),
        embedder=build_embedder(settings),
        images=build_images(settings),
    )
    app = create_app(settings, engine, services)
    uvicorn.run(app, **uvicorn_options(settings))


WS_MAX_SIZE = 64 * 1024  # a play message is small (an action is 2 000 characters)


def uvicorn_options(settings: Settings) -> dict[str, Any]:
    """How uvicorn serves: behind the proxy, its forwarded scheme and client address count
    (so the /client page shows an https:// install line)."""
    return {
        "host": settings.host,
        "port": settings.port,
        "proxy_headers": True,
        "forwarded_allow_ips": settings.forwarded_allow_ips,
        "ws_max_size": WS_MAX_SIZE,
    }


async def _startup(settings: Settings) -> None:
    """Install the built-in packs (Warhammer Fantasy the first default), then create the
    admin account if it's configured."""
    engine = create_db_engine(settings.database_url)
    try:
        uow_factory = sql_uow_factory(engine)
        for result in await install_builtin_packs(uow_factory, utc_now):
            v, status = result.version, "new" if result.created else "unchanged"
            log.info("pack %s: revision %s (%s)", v.pack_id, v.revision, status)
        await choose_default_pack(uow_factory, utc_now)  # once: an admin's choice stands
        if settings.admin_password is not None:
            created = await BootstrapAdmin(uow_factory, Argon2Hasher(), utc_now).execute(
                settings.admin_username, settings.admin_password.get_secret_value()
            )
            log.info("admin %s: %s", settings.admin_username, "created" if created else "exists")
    finally:
        await engine.dispose()
