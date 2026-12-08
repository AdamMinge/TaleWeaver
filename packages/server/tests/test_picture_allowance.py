"""A player can queue only so many new pictures an hour: nobody fills the GPU's queue with
a whole pack. Asking again for one already queued costs nothing; admins aren't counted."""

from builders import FakeClock
from fakes import MemoryStore, memory_uow_factory
from pack_builders import BASE_ENTRIES
from picture_helpers import picture_world, styled_pack
from taleweaver_server.application.pictures.showing import (
    QUEUED,
    QueueAllowance,
    ShowPicture,
)
from taleweaver_server.application.pictures.subjects import PictureSubjects
from taleweaver_server.domain.models import UserRole
from taleweaver_server.domain.pictures import PictureKey


def item(id: str) -> PictureKey:
    return PictureKey.of("pack", "base", "item", id)


SOLDIER = PictureKey.of("pack", "base", "archetype", "soldier")  # the base pack's third


async def rig(per_hour: int = 2) -> tuple[ShowPicture, FakeClock, MemoryStore]:
    store, clock = MemoryStore(), FakeClock()
    factory = memory_uow_factory(store)
    await picture_world(factory, pack=styled_pack(entries=BASE_ENTRIES))
    show = ShowPicture(
        factory,
        PictureSubjects(),
        clock,
        enabled=True,
        allowance=QueueAllowance(clock, per_hour=per_hour),
    )
    return show, clock, store


async def test_a_player_queues_at_most_the_allowance_an_hour() -> None:
    show, clock, store = await rig()
    (mira,) = store.data.users.values()
    assert await show.execute(mira, item("sword")) is QUEUED
    assert await show.execute(mira, item("potion")) is QUEUED
    assert await show.execute(mira, SOLDIER) is None
    assert sorted(j.key for j in store.data.jobs.values()) == [
        "pack/base/item/potion",
        "pack/base/item/sword",
    ]
    clock.advance(minutes=61)
    assert await show.execute(mira, SOLDIER) is QUEUED


async def test_asking_again_for_a_queued_picture_costs_nothing() -> None:
    show, _, store = await rig()
    (mira,) = store.data.users.values()
    for _ in range(5):
        assert await show.execute(mira, item("sword")) is QUEUED
    assert await show.execute(mira, item("potion")) is QUEUED


async def test_admins_are_not_counted() -> None:
    show, _, store = await rig(per_hour=1)
    (mira,) = store.data.users.values()
    root = mira.model_copy(update={"role": UserRole.ADMIN})
    for key in (item("sword"), item("potion"), SOLDIER):
        assert await show.execute(root, key) is QUEUED
