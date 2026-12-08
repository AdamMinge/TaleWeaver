"""Pictures in the admin panel: a pack's counts and gallery, batches, remakes, the service."""

import pytest
from builders import T0, user
from picture_helpers import Rig, picture_world, styled_pack
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.pictures.admin import PictureAdmin
from taleweaver_server.application.pictures.making import BATCH, queue_picture
from taleweaver_server.domain.errors import ForbiddenError, ImageFailedError, NotFoundError
from taleweaver_server.domain.models import UserRole
from taleweaver_server.domain.pictures import PictureKey

ROOT = user("root", UserRole.ADMIN)
WOLF = PictureKey.of("pack", "base", "creature", "wolf")
SWORD = PictureKey.of("pack", "base", "item", "sword")
CUB = PictureKey.of("pack", "base", "creature", "cub")
NEW_ART = "art:\n  style: bright watercolour\n  avoid: text\n"


async def rigged() -> tuple[Rig, PictureAdmin]:
    rig = Rig()
    await picture_world(rig.factory)
    return rig, PictureAdmin(rig.factory, rig.subjects, rig.clock, rig.images)


async def make(rig: Rig, *keys: PictureKey) -> None:
    async with rig.factory() as uow:
        for key in keys:
            await queue_picture(uow, key, now=rig.clock())
        await uow.commit()
    await rig.run_all()


async def give_up(rig: Rig, key: PictureKey) -> None:
    rig.images.fail = ImageFailedError("node errors")
    async with rig.factory() as uow:
        await queue_picture(uow, key, now=rig.clock())
        await uow.commit()
    for _ in range(3):
        rig.later(60)
        await rig.runner.execute()
    rig.images.fail = None


def picture_jobs(rig: Rig) -> list[tuple[str, int, int]]:
    """(key, priority, remakes) of every queued picture job."""
    return sorted(
        (j.key, j.priority, int(j.payload["remakes"]))
        for j in rig.store.data.jobs.values()
        if j.kind == "picture" and j.status == "queued"
    )


async def test_counts_by_kind_made_missing_older_failed() -> None:
    rig, admin = await rigged()
    await make(rig, WOLF, SWORD)
    await give_up(rig, CUB)
    await PublishPackVersion(rig.factory, lambda: T0).execute(styled_pack(art=NEW_ART))
    await make(rig, PictureKey.of("pack", "base", "creature", "howler"))
    view = await admin.pack(ROOT, "base")
    creatures, items, archetypes = (view.counts[k] for k in ("creature", "item", "archetype"))
    assert (creatures.total, creatures.made, creatures.older) == (4, 2, 1)  # wolf older, howler new
    assert (creatures.failed, creatures.missing) == (1, 1)  # cub failed, alpha missing
    assert (items.total, items.made, items.older, items.missing) == (7, 1, 1, 6)
    assert (archetypes.total, archetypes.made, archetypes.missing) == (2, 0, 2)
    states = {row.key: row.state for row in view.items}
    assert states[WOLF.text] == "older" and states[CUB.text] == "failed"
    assert states["pack/base/creature/alpha"] == "missing"
    wolf = next(row for row in view.items if row.key == WOLF.text)
    assert wolf.name == "Wolf" and "grim oil" in wolf.prompt


async def test_gallery_filters_by_kind_and_state() -> None:
    rig, admin = await rigged()
    await make(rig, WOLF)
    made = await admin.pack(ROOT, "base", kind="creature", state="made")
    assert [row.key for row in made.items] == [WOLF.text]
    items = await admin.pack(ROOT, "base", kind="item")
    assert {row.kind for row in items.items} == {"item"} and len(items.items) == 7


async def test_gallery_is_searched_by_name_and_paged() -> None:
    _, admin = await rigged()
    wolves = await admin.pack(ROOT, "base", text="WOL")  # by name: Wolf and Alpha Wolf
    assert {row.subject for row in wolves.items} == {"wolf", "alpha"}
    assert wolves.paging.total == 2
    second = await admin.pack(ROOT, "base", page=2, size=5)
    assert second.paging.total == 13 and second.paging.pages == 3 and len(second.items) == 5
    assert second.counts["creature"].total == 4  # the counts are the whole pack's


async def test_make_missing_queues_batch_jobs_once() -> None:
    rig, admin = await rigged()
    await make(rig, WOLF)
    await give_up(rig, CUB)
    assert await admin.make_missing(ROOT, "base") == 11  # 13 subjects - wolf - cub (failed)
    assert await admin.make_missing(ROOT, "base") == 0  # all queued already
    jobs = picture_jobs(rig)
    assert len(jobs) == 11 and {p for _, p, _ in jobs} == {BATCH}
    assert WOLF.text not in {k for k, _, _ in jobs} and CUB.text not in {k for k, _, _ in jobs}
    assert (await admin.pack(ROOT, "base")).counts["creature"].queued == 2


async def test_stop_removes_only_this_packs_queued_batch_jobs() -> None:
    rig, admin = await rigged()
    await admin.make_missing(ROOT, "base")
    async with rig.factory() as uow:  # a player's own, and another pack's batch
        await queue_picture(uow, PictureKey.of("pack", "fen", "item", "a"), now=T0, priority=BATCH)
        await uow.commit()
    assert await admin.stop(ROOT, "base") == 13
    assert picture_jobs(rig) == [("pack/fen/item/a", BATCH, 0)]


async def test_remake_older_queues_remakes_as_a_batch() -> None:
    rig, admin = await rigged()
    await make(rig, WOLF, SWORD)
    await PublishPackVersion(rig.factory, lambda: T0).execute(styled_pack(art=NEW_ART))
    assert await admin.remake_older(ROOT, "base") == 2
    assert picture_jobs(rig) == [(WOLF.text, BATCH, 1), (SWORD.text, BATCH, 1)]


async def test_remake_queues_next_seed_at_normal_priority() -> None:
    rig, admin = await rigged()
    await make(rig, WOLF)
    await admin.remake(ROOT, WOLF.text)
    assert picture_jobs(rig) == [(WOLF.text, 0, 1)]
    await rig.run_all()
    async with rig.factory() as uow:
        info = await uow.pictures.info(WOLF.text)
    assert info is not None and info.remakes == 1


async def test_remake_of_a_missing_one_makes_it() -> None:
    rig, admin = await rigged()
    await admin.remake(ROOT, SWORD.text)
    assert picture_jobs(rig) == [(SWORD.text, 0, 0)]


async def test_retry_failed_requeues() -> None:
    rig, admin = await rigged()
    await give_up(rig, CUB)
    assert await admin.retry_failed(ROOT, "base") == 1
    assert picture_jobs(rig) == [(CUB.text, BATCH, 0)]
    await rig.run_all()
    assert (await admin.pack(ROOT, "base")).counts["creature"].failed == 0


async def test_actions_are_audited() -> None:
    rig, admin = await rigged()
    await make(rig, WOLF)
    await admin.make_missing(ROOT, "base")
    await admin.stop(ROOT, "base")
    await admin.remake_older(ROOT, "base")
    await admin.retry_failed(ROOT, "base")
    await admin.remake(ROOT, WOLF.text)
    async with rig.factory() as uow:
        entries = await uow.audit.recent(10, 0)
    assert sorted((e.action, e.target) for e in entries) == sorted(
        [
            ("make_pictures", "base"),
            ("stop_pictures", "base"),
            ("remake_older_pictures", "base"),
            ("retry_failed_pictures", "base"),
            ("remake_picture", WOLF.text),
        ]
    )
    made = next(e for e in entries if e.action == "make_pictures")
    assert made.detail == {"queued": 12}


async def test_only_admins() -> None:
    _, admin = await rigged()
    with pytest.raises(ForbiddenError):
        await admin.pack(user(), "base")
    with pytest.raises(ForbiddenError):
        await admin.remake(user(), WOLF.text)


async def test_an_unknown_pack_or_key_is_not_found() -> None:
    _, admin = await rigged()
    with pytest.raises(NotFoundError):
        await admin.pack(ROOT, "nope")
    with pytest.raises(NotFoundError):
        await admin.remake(ROOT, "pack/base/spell/x")


async def test_game_pictures_lists_the_games_own() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)
    admin = PictureAdmin(rig.factory, rig.subjects, rig.clock, rig.images)
    hero = PictureKey.of("game", str(game_id), "member", "hero")
    await make(rig, hero)
    async with rig.factory() as uow:
        sheet = (await uow.party.members(game_id))[0]
    rows = await admin.game(ROOT, game_id)
    assert [(r.key, r.name, r.state) for r in rows] == [(hero.text, sheet.name, "made")]


async def test_status_says_configured_reachable_and_queued() -> None:
    rig, admin = await rigged()
    await admin.make_missing(ROOT, "base")
    status = await admin.status(ROOT)
    assert (status.configured, status.reachable, status.queued) == (True, True, 13)
    rig.images.up = False
    assert (await admin.status(ROOT)).reachable is False
    off = PictureAdmin(rig.factory, rig.subjects, rig.clock, None)
    assert (await off.status(ROOT)).configured is False


async def test_picture_bytes_for_admins() -> None:
    rig, admin = await rigged()
    await make(rig, WOLF)
    found = await admin.picture(ROOT, WOLF.text)
    assert found is not None and found[1][8:12] == b"WEBP"
    assert await admin.picture(ROOT, SWORD.text) is None


async def test_a_game_picture_that_gave_up_is_listed_and_can_be_made_again() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)
    admin = PictureAdmin(rig.factory, rig.subjects, rig.clock, rig.images)
    hero = PictureKey.of("game", str(game_id), "member", "hero")
    await give_up(rig, hero)
    rows = await admin.game(ROOT, game_id)
    assert [(r.key, r.state, r.prompt) for r in rows] == [(hero.text, "failed", "")]
    await admin.remake(ROOT, hero.text)
    await rig.run_all()
    assert [r.state for r in await admin.game(ROOT, game_id)] == ["made"]
