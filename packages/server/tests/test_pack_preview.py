"""Previewing packs in the admin: the overview, browsing entries (every kind, searched and
paged), one entry in full (what it names, what names it, its picture prompt), the cache."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from builders import user
from pack_admin_helpers import Shelf, as_zip, shelf
from pack_builders import BASE_ENTRIES, CREATURE_ENTRIES, pack_files
from taleweaver_engine.packs import PackFiles
from taleweaver_server.application import pack_preview
from taleweaver_server.application.pack_preview import (
    BrowseEntries,
    ResolvedVersions,
    ShowEntry,
    ShowPackOverview,
)
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.errors import ForbiddenError, NotFoundError
from taleweaver_server.domain.models import PackVersion

DUELIST = (
    "- {kind: archetype, id: duelist, attributes: {agility: 4}, equipment: {main_hand: sword}}\n"
)
NO_SWORD = BASE_ENTRIES.replace(
    "- {kind: item, id: sword, slot: main_hand, value: 10, attack: {source: slash, power: 4}}\n",
    "",
).replace("  equipment: {main_hand: sword}\n", "")
ART = (
    'art:\n  style: ink wash\n  avoid: colour\n  framing:\n    archetype: "a sketch of {subject}"\n'
)


def tools(s: Shelf) -> tuple[BrowseEntries, ShowEntry, ShowPackOverview]:
    cache = ResolvedVersions()
    return (
        BrowseEntries(s.factory, cache),
        ShowEntry(s.factory, cache),
        ShowPackOverview(s.factory, cache),
    )


async def live(s: Shelf, pack_id: str = "base") -> PackVersion:
    async with s.factory() as uow:
        found = await uow.packs.latest_published(pack_id)
    assert found is not None
    return found


async def draft(s: Shelf, files: PackFiles) -> UUID:
    report = await s.upload().execute(s.admin, as_zip(files))
    assert report.version is not None, report.errors
    return report.version.id


async def with_art(files: PackFiles, art: str = ART) -> PackFiles:
    return PackFiles(manifest=files.manifest + art, entries=files.entries, setting=files.setting)


# --- browsing ---------------------------------------------------------------------------


async def test_every_kind_is_listed_at_first_in_kind_order() -> None:
    s = await shelf()
    browse, _, _ = tools(s)
    page = await browse.execute(s.admin, (await live(s)).id)
    assert list(page.kinds.items()) == [
        ("archetype", 2),
        ("item", 2),
        ("status", 2),
        ("skill", 1),
        ("source", 2),
    ]
    assert page.kind == "" and page.paging.total == 9
    assert [(c.kind, c.id) for c in page.entries][:4] == [
        ("archetype", "scout"),
        ("archetype", "soldier"),
        ("item", "potion"),
        ("item", "sword"),
    ]


async def test_a_kind_lists_its_entries_with_their_facts_and_origin() -> None:
    s = await shelf(published=False)
    await PublishPackVersion(s.factory, s.clock).execute(pack_files(currency="crowns"))
    browse, _, _ = tools(s)
    page = await browse.execute(s.admin, (await live(s)).id, kind="item")
    assert [c.id for c in page.entries] == ["potion", "sword"]
    sword = page.entries[1]
    assert sword.facts == ["level 1", "main hand", "10 crowns", "slash 4"]
    assert sword.origin == "base/core.yaml" and sword.picture == "pack/base/item/sword"
    statuses = await browse.execute(s.admin, (await live(s)).id, kind="status")
    assert all(c.picture == "" for c in statuses.entries)  # no pictures for statuses


async def test_search_matches_id_name_or_description_and_pages() -> None:
    s = await shelf(published=False)
    await PublishPackVersion(s.factory, s.clock).execute(
        pack_files(entries=BASE_ENTRIES + CREATURE_ENTRIES)
    )
    browse, _, _ = tools(s)
    version = (await live(s)).id
    by_name = await browse.execute(s.admin, version, text="  GREAT axe ")
    assert [c.id for c in by_name.entries] == ["greataxe"] and by_name.text == "GREAT axe"
    by_words = await browse.execute(s.admin, version, text="every foe")
    assert [c.id for c in by_words.entries] == ["cleave"]
    wolves = await browse.execute(s.admin, version, kind="creature", text="wolf")
    assert {c.id for c in wolves.entries} == {"wolf", "alpha"}
    second = await browse.execute(s.admin, version, page=2, size=5)
    assert second.paging.number == 2 and len(second.entries) == 5
    beyond = await browse.execute(s.admin, version, page=99, size=5)
    assert beyond.paging.number == beyond.paging.pages  # the last page there is
    odd = await browse.execute(s.admin, version, kind="spell")
    assert odd.kind == ""  # an unknown kind is every kind


async def test_a_draft_is_shown_as_a_new_game_would_get_it() -> None:
    s = await shelf()
    browse, _, _ = tools(s)
    child = await draft(s, pack_files("child", extends="base", entries=DUELIST))
    page = await browse.execute(s.admin, child, kind="archetype")
    assert page.errors == [] and page.kinds["item"] == 2  # the base pack's items too
    origins = {c.id: c.origin for c in page.entries}
    assert origins == {
        "duelist": "child/core.yaml",
        "scout": "base/core.yaml",
        "soldier": "base/core.yaml",
    }
    assert page.entries[0].picture == "pack/child/archetype/duelist"


async def test_a_draft_that_no_longer_resolves_shows_its_own_entries_and_why() -> None:
    s = await shelf()
    browse, show, _ = tools(s)
    child = await draft(s, pack_files("child", extends="base", entries=DUELIST))
    await PublishPackVersion(s.factory, s.clock).execute(pack_files(entries=NO_SWORD, version=2))
    page = await browse.execute(s.admin, child)
    assert [c.id for c in page.entries] == ["duelist"]
    assert any("sword" in e for e in page.errors)
    view = await show.execute(s.admin, child, "archetype", "duelist")
    ((label, (link,)),) = view.refers_to
    assert label == "Equipment" and link.id == "sword" and not link.found


async def test_unknown_versions_and_non_admins_are_refused() -> None:
    s = await shelf()
    browse, show, overview = tools(s)
    with pytest.raises(NotFoundError):
        await browse.execute(s.admin, uuid4())
    with pytest.raises(NotFoundError):
        await show.execute(s.admin, (await live(s)).id, "item", "nothing")
    with pytest.raises(ForbiddenError):
        await browse.execute(user("mira"), (await live(s)).id)
    with pytest.raises(ForbiddenError):
        await overview.execute(user("mira"), [await live(s)])


# --- one entry --------------------------------------------------------------------------


async def test_an_entry_shows_what_it_names_and_what_names_it() -> None:
    s = await shelf()
    _, show, _ = tools(s)
    version = (await live(s)).id
    soldier = await show.execute(s.admin, version, "archetype", "soldier")
    names = {label: [link.id for link in links] for label, links in soldier.refers_to}
    assert names == {"Skills": ["melee"], "Equipment": ["sword"], "Inventory": ["potion"]}
    assert soldier.fields["attributes"] == {
        "might": 4,
        "agility": 3,
        "wits": 1,
        "spirit": 1,
        "presence": 1,
    }
    assert '"id": "soldier"' in soldier.dump
    sword = await show.execute(s.admin, version, "item", "sword")
    assert [(kind, [link.id for link in links]) for kind, links in sword.used_by] == [
        ("archetype", ["soldier"])
    ]
    slash = await show.execute(s.admin, version, "source", "slash")
    assert [(kind, [link.name for link in links]) for kind, links in slash.used_by] == [
        ("item", ["Sword"])
    ]
    assert slash.picture is None  # damage sources have no pictures


async def test_effects_name_their_sources_and_statuses() -> None:
    s = await shelf(published=False)
    await PublishPackVersion(s.factory, s.clock).execute(
        pack_files(entries=BASE_ENTRIES + CREATURE_ENTRIES)
    )
    _, show, _ = tools(s)
    version = (await live(s)).id
    howl = await show.execute(s.admin, version, "ability", "howl")
    assert [(label, [link.id for link in links]) for label, links in howl.refers_to] == [
        ("Effects", ["slash", "stun"])
    ]
    assert [(k, [link.id for link in links]) for k, links in howl.used_by] == [
        ("creature", ["howler"])
    ]
    wolf = await show.execute(s.admin, version, "creature", "wolf")
    assert dict(wolf.refers_to)["Loot"][0].name == "Potion"


async def test_the_picture_prompt_is_this_versions_own() -> None:
    s = await shelf()
    _, show, _ = tools(s)
    published = await show.execute(s.admin, (await live(s)).id, "archetype", "soldier")
    assert published.picture is not None
    assert published.picture.key == "pack/base/archetype/soldier"
    assert published.picture.framing == "archetype"
    assert "Soldier, carrying Sword" in published.picture.prompt
    assert (published.picture.width, published.picture.height) == (832, 1216)
    restyled = await draft(s, await with_art(pack_files(version=2)))
    view = await show.execute(s.admin, restyled, "archetype", "soldier")
    assert view.picture is not None
    assert view.picture.prompt == "a sketch of Soldier, carrying Sword, ink wash"
    assert view.picture.negative == "colour, nudity, nsfw, sexual content, explicit gore"


# --- the overview -----------------------------------------------------------------------


async def test_the_overview_describes_the_latest_published_version() -> None:
    s = await shelf(published=False)
    await PublishPackVersion(s.factory, s.clock).execute(pack_files(currency="crowns"))
    await draft(s, await with_art(pack_files(version=2, currency="crowns")))
    _, _, overview = tools(s)
    async with s.factory() as uow:
        versions = await uow.packs.versions("base")
    assert [v.revision for v in versions] == [2, 1]
    o = await overview.execute(s.admin, versions)
    assert o.version.revision == 1  # published beats a newer draft
    assert o.counts == {"archetype": 2, "item": 2, "status": 2, "skill": 1, "source": 2}
    assert o.currency == "crowns" and o.setting == "# A world" and o.chain == ("base",)
    assert not o.art_set and all(f.default for f in o.framings)
    assert [c.id for c in o.callings] == ["scout", "soldier"]
    assert o.callings[1].facts[0].startswith("MIG 4 · AGI 3")


async def test_a_draft_only_pack_is_described_by_its_draft() -> None:
    s = await shelf()
    await draft(s, await with_art(pack_files("sea", extends="base", entries=DUELIST)))
    _, _, overview = tools(s)
    async with s.factory() as uow:
        versions = await uow.packs.versions("sea")
    o = await overview.execute(s.admin, versions)
    assert not o.version.published and o.extends == ["base"] and o.chain == ("base", "sea")
    assert o.art_set and o.art.style == "ink wash"
    framed = {f.kind: f for f in o.framings}
    assert not framed["archetype"].default and framed["item"].default


# --- the cache ----------------------------------------------------------------------------


async def test_a_version_is_resolved_once_until_an_ancestor_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    real = pack_preview.load_pack

    def counted(pack_id: str, *args: Any, **kwargs: Any) -> Any:
        calls.append(pack_id)
        return real(pack_id, *args, **kwargs)

    monkeypatch.setattr(pack_preview, "load_pack", counted)
    s = await shelf()
    browse, show, _ = tools(s)
    child = await draft(s, pack_files("child", extends="base", entries=DUELIST))
    await browse.execute(s.admin, child)
    await browse.execute(s.admin, child, kind="item", text="sword")
    await show.execute(s.admin, child, "archetype", "duelist")
    assert calls == ["child"]
    await PublishPackVersion(s.factory, s.clock).execute(pack_files(version=2))
    await browse.execute(s.admin, child)  # a new base: resolved again
    assert calls == ["child", "child"]


async def test_the_cache_keeps_only_the_most_recent_versions() -> None:
    s = await shelf()
    cache = ResolvedVersions(size=1)
    base = await live(s)
    child = await draft(s, pack_files("child", extends="base", entries=DUELIST))
    async with s.factory() as uow:
        first = await cache.get(uow, base)
        child_version = await uow.packs.get_version(child)
        assert child_version is not None
        await cache.get(uow, child_version)
        assert await cache.get(uow, base) is not first  # pushed out, resolved again
