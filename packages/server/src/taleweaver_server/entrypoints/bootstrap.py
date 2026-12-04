"""Start-up work after migrations: install (or update) the built-in packs."""

from datetime import UTC, datetime

from taleweaver_engine.packs import MANIFEST_FILE

from taleweaver_server.adapters.packs.files import BUILTIN_PACKS_DIR, read_pack_dir
from taleweaver_server.application.packs import PublishPackVersion, PublishResult
from taleweaver_server.application.settings import DEFAULT_PACK_KEY
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory


def utc_now() -> datetime:
    return datetime.now(UTC)


async def install_builtin_packs(
    uow_factory: UnitOfWorkFactory, clock: Clock
) -> list[PublishResult]:
    """Publish each built-in pack folder; unchanged packs are left as they are."""
    publish = PublishPackVersion(uow_factory, clock)
    folders = sorted(p for p in BUILTIN_PACKS_DIR.iterdir() if (p / MANIFEST_FILE).is_file())
    return [await publish.execute(read_pack_dir(folder), builtin=True) for folder in folders]


FIRST_DEFAULT_PACK = "warhammer_fantasy"


async def choose_default_pack(uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
    """Warhammer Fantasy is the default pack until an admin says otherwise: set only when
    no default was ever stored (a cleared default is stored as "" and stays cleared)."""
    async with uow_factory() as uow:
        if DEFAULT_PACK_KEY in await uow.settings.all():
            return
        if await uow.packs.latest_published(FIRST_DEFAULT_PACK) is None:
            return
        await uow.settings.put(DEFAULT_PACK_KEY, FIRST_DEFAULT_PACK, clock(), None)
        await uow.commit()
