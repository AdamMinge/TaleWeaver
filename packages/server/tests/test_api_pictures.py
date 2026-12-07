"""Serving pictures: 200 with the WebP when made, 202 (and queued) while not, 404 for
anything a player mustn't see or that can't have one."""

from uuid import UUID

import httpx
from api_helpers import MemoryApp, client, login, memory_app
from builders import T0
from fakes import FakeImageGenerator, memory_uow_factory
from picture_helpers import styled_pack
from taleweaver_server.application.games import CreateGame, NewGame
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.pictures.making import queue_picture
from taleweaver_server.domain.models import UserRole
from taleweaver_server.domain.pictures import PictureKey
from taleweaver_server.domain.world import Entity, EntityKind


async def setup(*, images: bool = True) -> tuple[MemoryApp, UUID]:
    app = memory_app(images=FakeImageGenerator() if images else None)
    factory = memory_uow_factory(app.store)
    await PublishPackVersion(factory, app.clock).execute(styled_pack())
    mira = await app.add_user("mira")
    await app.add_user("tom")
    await app.add_user("root", role=UserRole.ADMIN)
    game_id = await CreateGame(factory, app.clock, lambda: 7).execute(
        NewGame(
            owner_id=mira.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Ashes",
        )
    )
    return app, game_id


async def put_entity(
    app: MemoryApp, game_id: UUID, id: str, *, secret: bool = False, **kw: object
) -> None:
    async with memory_uow_factory(app.store)() as uow:
        await uow.entities.put(
            Entity(
                game_id=game_id,
                id=id,
                kind=kw.pop("kind", EntityKind.PERSON),  # type: ignore[arg-type]
                name=id.title(),
                summary="Someone.",
                secret=secret,
                created_turn=1,
                updated_turn=1,
                **kw,  # type: ignore[arg-type]
            )
        )
        await uow.commit()


def jobs(app: MemoryApp) -> list[str]:
    return sorted(j.key for j in app.store.data.jobs.values())


async def make_all(app: MemoryApp) -> None:
    from taleweaver_server.entrypoints.wiring import build_worker

    worker = build_worker(app.services, memory_uow_factory(app.store), {"picture"})
    while await worker.execute():
        pass


async def get(c: httpx.AsyncClient, path: str, who: str = "mira", **headers: str) -> httpx.Response:
    return await c.get(path, headers={**await login(c, who), **headers})


async def test_missing_picture_is_queued_and_answers_202() -> None:
    app, _ = await setup()
    async with client(app.app) as c:
        r = await get(c, "/packs/base/pictures/creature/wolf")
    assert r.status_code == 202 and r.headers["retry-after"] == "5"
    assert jobs(app) == ["pack/base/creature/wolf"]


async def test_ready_picture_is_served_with_etag_and_304() -> None:
    app, _ = await setup()
    async with client(app.app) as c:
        await get(c, "/packs/base/pictures/creature/wolf")
        await make_all(app)
        r = await get(c, "/packs/base/pictures/creature/wolf")
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
        assert r.content[8:12] == b"WEBP"
        assert r.headers["cache-control"] == "private, no-cache"
        etag = r.headers["etag"]
        again = await get(c, "/packs/base/pictures/creature/wolf", **{"If-None-Match": etag})
    assert again.status_code == 304


async def test_other_players_game_picture_is_404_admin_sees_it() -> None:
    app, game_id = await setup()
    path = f"/games/{game_id}/pictures/member/hero"
    async with client(app.app) as c:
        assert (await get(c, path, "tom")).status_code == 404
        assert jobs(app) == []
        assert (await get(c, path, "root")).status_code == 202
        assert (await get(c, path, "mira")).status_code == 202


async def test_secret_entity_picture_is_404_and_not_queued() -> None:
    app, game_id = await setup()
    await put_entity(app, game_id, "baron", secret=True)
    async with client(app.app) as c:
        r = await get(c, f"/games/{game_id}/pictures/entity/baron")
    assert r.status_code == 404 and jobs(app) == []


async def test_snapshot_item_in_a_game_uses_the_pack_key() -> None:
    app, game_id = await setup()
    async with client(app.app) as c:
        r = await get(c, f"/games/{game_id}/pictures/item/sword")
    assert r.status_code == 202 and jobs(app) == ["pack/base/item/sword"]
    (job,) = app.store.data.jobs.values()
    assert job.payload["game_hint"] == str(game_id) and job.game_id is None


async def test_generated_creature_uses_the_game_key() -> None:
    from taleweaver_engine.content import Creature

    app, game_id = await setup()
    async with memory_uow_factory(app.store)() as uow:
        wolf = Creature.model_validate(
            {"id": "bog-hag", "name": "Bog Hag", "level": 2, "attributes": {"might": 2}}
        )
        await uow.content.add_generated(game_id, wolf)
        await uow.commit()
    async with client(app.app) as c:
        r = await get(c, f"/games/{game_id}/pictures/creature/bog-hag")
    assert r.status_code == 202 and jobs(app) == [f"game/{game_id}/creature/bog-hag"]


async def test_recruited_member_uses_the_entity_picture() -> None:
    app, game_id = await setup()
    await put_entity(app, game_id, "greta")
    async with memory_uow_factory(app.store)() as uow:
        (hero,) = await uow.party.members(game_id)
        await uow.party.add(
            game_id,
            hero.model_copy(update={"id": "greta", "name": "Greta"}),
            position=1,
            is_hero=False,
        )
        await uow.commit()
    async with client(app.app) as c:
        r = await get(c, f"/games/{game_id}/pictures/member/greta")
    assert r.status_code == 202 and jobs(app) == [f"game/{game_id}/entity/greta"]


async def test_failed_picture_is_404_and_not_requeued() -> None:
    app, _ = await setup()
    async with memory_uow_factory(app.store)() as uow:
        await queue_picture(uow, PictureKey.of("pack", "base", "creature", "wolf"), now=T0)
        await uow.commit()
    async with memory_uow_factory(app.store)() as uow:
        job = await uow.jobs.claim(T0, T0)
        assert job is not None
        await uow.jobs.give_up(job.id, "ImageFailedError", T0)
        await uow.commit()
    async with client(app.app) as c:
        r = await get(c, "/packs/base/pictures/creature/wolf")
    assert r.status_code == 404 and len(app.store.data.jobs) == 1


async def test_pictures_off_is_404_and_user_info_says_so() -> None:
    app, _ = await setup(images=False)
    async with client(app.app) as c:
        r = await get(c, "/packs/base/pictures/creature/wolf")
        me = (await c.get("/me", headers=await login(c))).json()
    assert r.status_code == 404 and jobs(app) == [] and me["pictures"] is False
    on, _ = await setup()
    async with client(on.app) as c:
        assert (await c.get("/me", headers=await login(c))).json()["pictures"] is True


async def test_bad_kind_or_subject_is_404() -> None:
    app, game_id = await setup()
    async with client(app.app) as c:
        for path in (
            "/packs/base/pictures/member/hero",
            "/packs/base/pictures/creature/dragon",
            "/packs/nope/pictures/creature/wolf",
            "/packs/base/pictures/creature/Wolf",
            f"/games/{game_id}/pictures/archetype/soldier",
            "/games/0b6f2c56-3d0b-4c58-9b65-5b1e7e0d6a10/pictures/member/hero",
        ):
            assert (await get(c, path)).status_code == 404, path
    assert jobs(app) == []


async def test_logged_out_is_401() -> None:
    app, _ = await setup()
    async with client(app.app) as c:
        assert (await c.get("/packs/base/pictures/creature/wolf")).status_code == 401
