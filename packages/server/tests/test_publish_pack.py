import asyncio

import pytest
from builders import T0
from fakes import memory_uow_factory
from pack_builders import pack_files
from taleweaver_engine.packs import PackError
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.ports import UnitOfWorkFactory


def publisher(factory: UnitOfWorkFactory) -> PublishPackVersion:
    return PublishPackVersion(factory, lambda: T0)


async def test_publish_creates_revision_one_and_is_idempotent() -> None:
    factory = memory_uow_factory()
    first = await publisher(factory).execute(pack_files(), builtin=True)
    again = await publisher(factory).execute(pack_files(), builtin=True)
    assert (first.created, first.version.revision, first.version.builtin) == (True, 1, True)
    assert (again.created, again.version.id) == (False, first.version.id)
    assert (first.version.name, first.version.manifest_version) == ("Base", 1)


async def test_changed_text_creates_next_revision() -> None:
    factory = memory_uow_factory()
    await publisher(factory).execute(pack_files())
    second = await publisher(factory).execute(pack_files(setting="# Changed"))
    assert (second.created, second.version.revision) == (True, 2)
    async with factory() as uow:
        latest = await uow.packs.latest_published("base")
    assert latest == second.version


async def test_child_resolves_against_latest_published_parent() -> None:
    factory = memory_uow_factory()
    await publisher(factory).execute(pack_files())
    child = await publisher(factory).execute(pack_files("child", extends="base", entries="[]"))
    assert child.created


async def test_unpublished_parent_is_a_pack_error_and_stores_nothing() -> None:
    factory = memory_uow_factory()
    with pytest.raises(PackError, match="pack 'child' extends unknown pack 'base'"):
        await publisher(factory).execute(pack_files("child", extends="base", entries="[]"))
    async with factory() as uow:
        assert await uow.packs.list_packs() == []


async def test_invalid_pack_stores_nothing() -> None:
    factory = memory_uow_factory()
    bad = pack_files(
        entries="- {kind: ability, id: zap, target: one_enemy, effects: [{damage: {source: ice}}]}"
    )
    with pytest.raises(PackError) as e:
        await publisher(factory).execute(bad)
    assert "base/core.yaml: zap: unknown source 'ice'" in e.value.errors
    async with factory() as uow:
        assert await uow.packs.list_packs() == []


async def test_broken_manifest_is_a_pack_error() -> None:
    files = pack_files()
    broken = type(files)(manifest="id: x\n", entries=files.entries, setting="")
    with pytest.raises(PackError):
        await publisher(memory_uow_factory()).execute(broken)


async def test_republishing_an_earlier_text_makes_it_latest_again() -> None:
    factory = memory_uow_factory()
    await publisher(factory).execute(pack_files(setting="# v1"))
    await publisher(factory).execute(pack_files(setting="# v2"))
    reverted = await publisher(factory).execute(pack_files(setting="# v1"))
    assert (reverted.created, reverted.version.revision) == (True, 3)
    async with factory() as uow:
        latest = await uow.packs.latest_published("base")
    assert latest is not None and latest.files.setting == "# v1"


@pytest.mark.parametrize("same_text", [True, False])
async def test_concurrent_publishes_are_serialized(
    uow_factory: UnitOfWorkFactory, same_text: bool
) -> None:
    other = pack_files() if same_text else pack_files(setting="# other")
    results = await asyncio.gather(
        publisher(uow_factory).execute(pack_files()), publisher(uow_factory).execute(other)
    )
    if same_text:
        assert sorted(r.created for r in results) == [False, True]
    else:
        assert sorted(r.version.revision for r in results) == [1, 2]
