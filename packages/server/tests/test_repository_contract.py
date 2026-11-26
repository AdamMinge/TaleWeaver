"""One behaviour, two implementations: every test runs on the in-memory fakes and Postgres."""

import pytest
from builders import at, game, state, user, version
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import Item, Skill, Status
from taleweaver_engine.stats import Attributes
from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import GameClock, GameOptions, RollFrequency
from taleweaver_server.domain.ports import UnitOfWorkFactory


async def test_user_round_trip_and_case_insensitive_lookup(uow_factory: UnitOfWorkFactory) -> None:
    u = user("Mira")
    async with uow_factory() as uow:
        await uow.users.add(u)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.users.get(u.id) == u
        assert await uow.users.by_username("mIRA") == u
        assert await uow.users.by_username("nobody") is None


async def test_duplicate_username_is_a_domain_error(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        await uow.users.add(user("Mira"))
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(DomainError, match="username already taken"):
            await uow.users.add(user("mira"))


async def test_uncommitted_changes_are_rolled_back(uow_factory: UnitOfWorkFactory) -> None:
    u = user()
    async with uow_factory() as uow:
        await uow.users.add(u)
    async with uow_factory() as uow:
        assert await uow.users.get(u.id) is None


async def test_exceptions_roll_back(uow_factory: UnitOfWorkFactory) -> None:
    u = user()
    with pytest.raises(RuntimeError):
        async with uow_factory() as uow:
            await uow.users.add(u)
            raise RuntimeError("boom")
    async with uow_factory() as uow:
        assert await uow.users.get(u.id) is None


async def test_pack_versions_revisions_checksums_and_latest_published(
    uow_factory: UnitOfWorkFactory,
) -> None:
    v1 = version(revision=1, checksum="a")
    v2 = version(revision=2, checksum="b")
    v3 = version(revision=3, checksum="c", published=False)
    async with uow_factory() as uow:
        assert await uow.packs.next_revision("p") == 1
        for v in (v1, v2, v3):
            await uow.packs.add_version(v)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.packs.next_revision("p") == 4
        assert await uow.packs.latest_published("p") == v2
        assert await uow.packs.by_checksum("p", "a") == v1
        assert await uow.packs.by_checksum("p", "zzz") is None
        assert await uow.packs.get_version(v3.id) == v3
        assert await uow.packs.latest_published("nope") is None


async def test_list_packs_summaries(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        await uow.packs.add_version(version("witcher", 1, "w1", builtin=True))
        await uow.packs.add_version(version("lowlands", 1, "l1"))
        await uow.packs.add_version(version("lowlands", 2, "l2", name="The Lowlands"))
        await uow.commit()
    async with uow_factory() as uow:
        summaries = await uow.packs.list_packs()
    assert [(s.pack_id, s.name, s.builtin, s.latest_revision) for s in summaries] == [
        ("lowlands", "The Lowlands", False, 2),
        ("witcher", "Witcher", True, 1),
    ]


async def setup_game(uow_factory: UnitOfWorkFactory, minutes: int = 0):  # type: ignore[no-untyped-def]
    owner, v = user(f"owner{minutes}"), version(checksum=f"c{minutes}", revision=minutes + 1)
    g = game(owner.id, v, minutes=minutes)
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(g, state(g.id))
        await uow.commit()
    return owner, g


async def test_game_and_state_round_trip(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    changed = state(
        g.id,
        clock=GameClock(day=3, hour=21),
        location_id="wendt",
        turn=7,
        coins=12,
        pending_fight={"enemies": ["wolf"]},
        haggles={"haske": {"day": 2, "pct": -10}},
    )
    async with uow_factory() as uow:
        await uow.games.save_state(changed)
        await uow.games.touch(g.id, at(99))
        await uow.commit()
    async with uow_factory() as uow:
        loaded = await uow.games.get(g.id)
        assert loaded == g.model_copy(update={"last_played_at": at(99)})
        assert await uow.games.get_state(g.id) == changed


async def test_game_options_survive(uow_factory: UnitOfWorkFactory) -> None:
    owner, v = user(), version()
    g = game(owner.id, v).model_copy(
        update={
            "options": GameOptions(
                narration_language="Polish", rolls=RollFrequency.FEW, permadeath=True
            )
        }
    )
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(g, state(g.id))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.games.get(g.id) == g


async def test_list_for_owner_newest_first(uow_factory: UnitOfWorkFactory) -> None:
    owner, v = user(), version()
    older, newer = game(owner.id, v, minutes=1), game(owner.id, v, minutes=5)
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(older, state(older.id))
        await uow.games.add(newer, state(newer.id))
        await uow.commit()
    async with uow_factory() as uow:
        assert [x.id for x in await uow.games.list_for_owner(owner.id)] == [newer.id, older.id]
        assert await uow.games.list_for_owner(user().id) == []


async def test_get_state_unknown_game_raises_not_found(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFoundError):
            await uow.games.get_state(user().id)
        assert await uow.games.get(user().id) is None


async def test_content_snapshot_round_trips_every_entry_and_generated_replaces(
    uow_factory: UnitOfWorkFactory,
) -> None:
    _, g = await setup_game(uow_factory)
    entries = [
        Skill(id="melee", attribute="might"),
        Status(
            id="bleed", stacking="intensity", effects=[{"damage": {"source": "slash", "power": 2}}]
        ),
        Item(
            id="potion",
            slot="consumable",
            value=10,
            use={"target": "self", "effects": [{"heal": {"power": 5}}]},
        ),
    ]
    charm = Item(id="gen:charm", slot="accessory", modifiers={"wits": 1})
    async with uow_factory() as uow:
        await uow.content.add_snapshot(g.id, entries)
        await uow.content.add_generated(g.id, charm)
        await uow.content.add_generated(g.id, charm.model_copy(update={"name": "Lucky Charm"}))
        await uow.commit()
    async with uow_factory() as uow:
        registry = await uow.content.registry(g.id)
    assert sorted(e.id for e in registry.entries()) == ["bleed", "gen:charm", "melee", "potion"]
    assert registry.get(Item, "gen:charm").name == "Lucky Charm"
    assert registry.get(Status, "bleed") == entries[1]


def sheet(id: str, **update: object) -> CharacterSheet:
    return CharacterSheet(id=id, name=id.title(), attributes=Attributes(might=4)).model_copy(
        update=update
    )


async def test_party_order_hero_and_save(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.party.add(g.id, sheet("mira_companion"), position=1, is_hero=False)
        await uow.party.add(g.id, sheet("hero"), position=0, is_hero=True)
        await uow.commit()
    async with uow_factory() as uow:
        assert [s.id for s in await uow.party.members(g.id)] == ["hero", "mira_companion"]
        assert (await uow.party.hero(g.id)).id == "hero"
        await uow.party.save(g.id, sheet("hero", hp=3))
        await uow.commit()
    async with uow_factory() as uow:
        assert (await uow.party.hero(g.id)).hp == 3
        with pytest.raises(NotFoundError):
            await uow.party.save(g.id, sheet("ghost"))


async def test_inventory_change_removes_at_zero_and_refuses_negative(
    uow_factory: UnitOfWorkFactory,
) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        assert await uow.inventory.change(g.id, "potion", 2) == 2
        assert await uow.inventory.change(g.id, "rope", 1) == 1
        assert await uow.inventory.change(g.id, "potion", -2) == 0
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.inventory.counts(g.id) == {"rope": 1}
        with pytest.raises(DomainError, match="not enough rope"):
            await uow.inventory.change(g.id, "rope", -2)
