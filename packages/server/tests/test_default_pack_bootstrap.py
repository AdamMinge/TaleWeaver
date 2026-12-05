"""At start-up Warhammer Fantasy becomes the default pack, once: an admin's later choice,
or a cleared default, is never overwritten."""

from builders import FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from pack_builders import pack_files
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.settings import DEFAULT_PACK_KEY
from taleweaver_server.domain.models import UserRole
from taleweaver_server.entrypoints.bootstrap import choose_default_pack


async def stored(factory) -> object:  # type: ignore[no-untyped-def]
    async with factory() as uow:
        return (await uow.settings.all()).get(DEFAULT_PACK_KEY)


async def test_bootstrap_sets_warhammer_as_default_once() -> None:
    from builders import T0
    from settings_helpers import DEFAULTS
    from taleweaver_server.application.pack_admin import SetDefaultPack
    from taleweaver_server.application.settings import LiveSettings

    factory, clock = memory_uow_factory(MemoryStore()), FakeClock()
    await choose_default_pack(factory, clock)  # nothing published yet: nothing set
    assert await stored(factory) is None
    await PublishPackVersion(factory, clock).execute(pack_files("warhammer_fantasy"), builtin=True)
    await PublishPackVersion(factory, clock).execute(pack_files("witcher"), builtin=True)
    await choose_default_pack(factory, clock)
    assert await stored(factory) == "warhammer_fantasy"
    admin = user("root", role=UserRole.ADMIN)
    async with factory() as uow:
        await uow.users.add(admin)
        await uow.commit()
    live = LiveSettings(factory, DEFAULTS)
    await SetDefaultPack(factory, clock, live).execute(admin, "witcher")
    await choose_default_pack(factory, clock)
    assert await stored(factory) == "witcher"
    clock.advance(seconds=1)
    await SetDefaultPack(factory, clock, live).execute(admin, "")  # cleared on purpose
    await choose_default_pack(factory, clock)
    assert await stored(factory) == ""
    del T0
