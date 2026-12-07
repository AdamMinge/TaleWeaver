import pytest
from builders import T0
from taleweaver_engine.packs import load_pack
from taleweaver_server.domain.ports import UnitOfWorkFactory
from taleweaver_server.entrypoints.bootstrap import install_builtin_packs

pytestmark = pytest.mark.docker


@pytest.mark.parametrize("uow_factory", ["sql"], indirect=True)
async def test_bootstrap_installs_both_builtins_once(uow_factory: UnitOfWorkFactory) -> None:
    first = await install_builtin_packs(uow_factory, lambda: T0)
    assert [(r.version.pack_id, r.version.revision, r.created) for r in first] == [
        ("warhammer_fantasy", 1, True),
        ("witcher", 1, True),
    ]
    again = await install_builtin_packs(uow_factory, lambda: T0)
    assert [r.created for r in again] == [False, False]


@pytest.mark.parametrize("uow_factory", ["sql"], indirect=True)
async def test_builtin_packs_round_trip_through_postgres(uow_factory: UnitOfWorkFactory) -> None:
    await install_builtin_packs(uow_factory, lambda: T0)
    async with uow_factory() as uow:
        stored = await uow.packs.latest_published("warhammer_fantasy")
    assert stored is not None
    files = stored.files.to_pack_files()
    resolved = load_pack("warhammer_fantasy", {"warhammer_fantasy": files}, validate=False)
    assert len(resolved.registry) == 1800


@pytest.mark.parametrize("pack_id", ["warhammer_fantasy", "witcher"])
def test_builtin_packs_have_art(pack_id: str) -> None:
    from taleweaver_engine.packs import parse_manifest
    from taleweaver_engine.packs.art import DEFAULT_FRAMING
    from taleweaver_server.adapters.packs.files import BUILTIN_PACKS_DIR, read_pack_dir

    art = parse_manifest(read_pack_dir(BUILTIN_PACKS_DIR / pack_id).manifest).art
    assert art is not None and art.style and art.avoid
    assert all("{subject}" in art.framing_for(kind) for kind in DEFAULT_FRAMING)
