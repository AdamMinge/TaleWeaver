"""Pictures in the admin pages: the pack's Pictures card and gallery, the game's grid, the
dashboard line and the admin's own picture route."""

import asyncio
import re

from admin_web_helpers import Site, site
from api_helpers import make_pictures
from fakes import FakeImageGenerator, memory_uow_factory
from picture_helpers import styled_pack
from taleweaver_server.application.games import NewGame
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.pictures.making import queue_picture
from taleweaver_server.domain.pictures import PictureKey

WOLF = PictureKey.of("pack", "base", "creature", "wolf")


def pictured(images: FakeImageGenerator | None = None) -> Site:
    s = site(images=images or FakeImageGenerator())
    asyncio.run(PublishPackVersion(memory_uow_factory(s.m.store), s.m.clock).execute(styled_pack()))
    s.login()
    return s


def queued(s: Site) -> list[tuple[str, int]]:
    return sorted((j.key, j.priority) for j in s.m.store.data.jobs.values() if j.status == "queued")


def test_pack_page_shows_pictures_card_and_buttons_work() -> None:
    s = pictured()
    page = s.client.get("/admin/packs/base").text
    assert "Pictures" in page and "Creatures" in page and "0 of 4" in page
    made = s.post("/admin/packs/base/pictures/make")
    assert made.status_code == 303 and made.headers["location"] == "/admin/packs/base"
    assert "Queued 13 pictures." in s.client.get(made.headers["location"]).text
    assert len(queued(s)) == 13 and {p for _, p in queued(s)} == {10}
    stopped = s.post("/admin/packs/base/pictures/stop")
    assert "Stopped 13 queued pictures." in s.client.get(stopped.headers["location"]).text
    assert queued(s) == []
    for action in ("remake-older", "retry"):
        assert s.post(f"/admin/packs/base/pictures/{action}").status_code == 303


def test_buttons_need_the_csrf_token() -> None:
    s = pictured()
    refused = s.client.post(
        "/admin/packs/base/pictures/make", data={"csrf": "0" * 32}, follow_redirects=False
    )
    assert refused.status_code == 403 and queued(s) == []


def test_pictures_off_hides_the_card() -> None:
    s = site()
    asyncio.run(PublishPackVersion(memory_uow_factory(s.m.store), s.m.clock).execute(styled_pack()))
    s.login()
    assert "Make missing pictures" not in s.client.get("/admin/packs/base").text
    assert s.client.get("/admin/packs/base/pictures").status_code == 404


def test_gallery_filters_and_remakes_one() -> None:
    s = pictured()
    page = s.client.get("/admin/packs/base/pictures?kind=creature&state=missing").text
    assert "Wolf" in page and "Sword" not in page
    done = s.post("/admin/pictures/remake", key=WOLF.text)
    assert done.status_code == 303 and done.headers["location"] == "/admin/packs/base/pictures"
    assert queued(s) == [(WOLF.text, 0)]
    odd = s.post("/admin/pictures/remake", key="pack/base/spell/x")
    assert odd.status_code == 404


def test_the_admin_sees_a_made_picture() -> None:
    s = pictured()
    asyncio.run(_make(s, WOLF))
    page = s.client.get("/admin/packs/base/pictures?state=made").text
    assert f'src="/admin/pictures/{WOLF.text}' in page and 'loading="lazy"' in page
    got = s.client.get(f"/admin/pictures/{WOLF.text}")
    assert got.status_code == 200 and got.headers["content-type"] == "image/webp"
    assert s.client.get("/admin/pictures/pack/base/item/sword").status_code == 404


def test_game_page_shows_its_pictures() -> None:
    s = pictured()
    game_id = asyncio.run(
        s.m.services.create_game.execute(
            NewGame(
                owner_id=s.admin.id,
                pack_id="base",
                archetype_id="soldier",
                hero_name="Mira",
                title="Ashes",
            )
        )
    )
    hero = PictureKey.of("game", str(game_id), "member", "hero")
    asyncio.run(_make(s, hero))
    page = s.client.get(f"/admin/games/{game_id}").text
    assert f"/admin/pictures/{hero.text}" in page and "Remake" in page


def test_dashboard_shows_image_service_state() -> None:
    images = FakeImageGenerator()
    s = pictured(images)
    assert "Image service" in s.client.get("/admin").text
    assert "reachable" in s.client.get("/admin").text
    images.up = False
    assert "not reachable" in s.client.get("/admin").text
    off = site()
    off.login()
    assert "not configured" in off.client.get("/admin").text


async def _make(s: Site, key: PictureKey) -> None:
    async with memory_uow_factory(s.m.store)() as uow:
        await queue_picture(uow, key, now=s.m.clock())
        await uow.commit()
    await make_pictures(s.m)


def test_gallery_finds_by_name_and_keeps_the_filters() -> None:
    s = pictured()
    page = s.client.get("/admin/packs/base/pictures?kind=creature&q=wolf").text
    assert "Alpha Wolf" in page and "1\N{EN DASH}2 of 2" in page
    assert "creature/howler" not in page and "creature/cub" not in page
    assert 'name="kind" value="creature"' in page and 'value="wolf"' in page
    state_link = re.search(r'href="([^"]*state=made[^"]*)"', page)
    assert state_link and "kind=creature" in state_link[1] and "q=wolf" in state_link[1]
