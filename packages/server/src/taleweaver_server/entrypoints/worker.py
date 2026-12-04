"""`taleweaver-worker`: run background jobs (memory passes, embeddings, recaps) until told
to stop. The same package and settings as the API; start as many as you like."""

import asyncio
import contextlib
import logging
import signal
import sys
from typing import Protocol

from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.adapters.db.migrate import migrate
from taleweaver_server.adapters.db.unit_of_work import sql_uow_factory
from taleweaver_server.adapters.security import Argon2Hasher
from taleweaver_server.config import Settings, SettingsError, load_settings

from .tasks import stop
from .wiring import build_embedder, build_llm, build_services, build_worker

POLL_SECONDS = 2.0
EXIT_BAD_SETTINGS = 2
log = logging.getLogger(__name__)


class JobRunner(Protocol):
    async def execute(self) -> bool: ...


async def run_worker(
    runner: JobRunner, stopping: asyncio.Event, *, poll_seconds: float = POLL_SECONDS
) -> None:
    """Run jobs until `stopping` is set; the job in hand always finishes first."""
    while not stopping.is_set():
        try:
            worked = await runner.execute()
        except Exception:  # the database went away, say: wait and try again
            log.exception("the job runner failed; retrying shortly")
            worked = False
        if not worked:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), poll_seconds)


async def _serve(settings: Settings) -> None:
    engine = create_db_engine(settings.database_url)
    uow_factory = sql_uow_factory(engine)
    services = build_services(
        settings,
        uow_factory,
        Argon2Hasher(),
        llm=build_llm(settings),
        embedder=build_embedder(settings),
    )
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopping.set)
    log.info("worker started")
    refreshing = asyncio.create_task(services.live.run())  # prices and cadence stay fresh
    try:
        await run_worker(build_worker(services, uow_factory), stopping)
    finally:
        await stop(refreshing)  # before the engine it reads through goes away
        await engine.dispose()
    log.info("worker stopped")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    try:
        settings = load_settings()
    except SettingsError as e:
        print(f"taleweaver-worker: {e}", file=sys.stderr)
        sys.exit(EXIT_BAD_SETTINGS)
    migrate(settings.database_url)
    asyncio.run(_serve(settings))
