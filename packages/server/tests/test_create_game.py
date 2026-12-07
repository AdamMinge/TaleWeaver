import time
from uuid import UUID

import pytest
from builders import T0, user
from fakes import MemoryStore, memory_uow_factory
from pack_builders import BASE_ENTRIES, pack_files
from pydantic import ValidationError
from taleweaver_engine.content import Archetype, Skill
from taleweaver_engine.dice import Dice
from taleweaver_server.application.games import (
    STARTING_COINS,
    CreateGame,
    LoadGameWorld,
    NewGame,
)
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import GameClock, User
from taleweaver_server.domain.ports import UnitOfWorkFactory
from taleweaver_server.entrypoints.bootstrap import install_builtin_packs

SEED = 1234


async def world(factory: UnitOfWorkFactory, *, owner: User | None = None) -> User:
    owner = owner or user()
    await PublishPackVersion(factory, lambda: T0).execute(pack_files(currency="crowns"))
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    return owner


def creator(factory: UnitOfWorkFactory) -> CreateGame:
    return CreateGame(factory, lambda: T0, lambda: SEED)


def new_game(owner: UUID, **update: object) -> NewGame:
    base = NewGame(
        owner_id=owner,
        pack_id="base",
        archetype_id="soldier",
        hero_name=" Mira ",
        title="Drowned Road",
        premise="A caravan vanished.",
    )
    return base.model_copy(update=update)


async def test_create_game_sets_up_hero_gear_purse_clock_and_dice() -> None:
    factory = memory_uow_factory()
    owner = await world(factory)
    game_id = await creator(factory).execute(new_game(owner.id))
    w = await LoadGameWorld(factory).execute(game_id, owner_id=owner.id)
    (hero,) = w.party
    assert (hero.id, hero.name, hero.archetype, hero.equipment) == (
        "hero",
        "Mira",
        "soldier",
        {"main_hand": "sword"},
    )
    assert w.inventory == {"potion": 2}
    assert (w.state.coins, w.state.clock, w.state.turn, w.state.location_id) == (
        STARTING_COINS,
        GameClock(day=1, hour=8),
        0,
        None,
    )
    assert w.state.dice == Dice(SEED).snapshot()
    assert (w.game.title, w.game.currency, w.game.setting) == (
        "Drowned Road",
        "crowns",
        "# A world",
    )
    assert [(c.pack_id, c.revision) for c in w.game.chain] == [("base", 1)]
    assert w.registry.get(Archetype, "scout").id == "scout"
    assert (w.game.created_at, w.game.last_played_at) == (T0, T0)


async def test_unknown_pack_user_or_archetype() -> None:
    store = MemoryStore()
    factory = memory_uow_factory(store)
    owner = await world(factory)
    with pytest.raises(NotFoundError, match="unknown pack: nope"):
        await creator(factory).execute(new_game(owner.id, pack_id="nope"))
    with pytest.raises(NotFoundError, match="unknown user"):
        await creator(factory).execute(new_game(user().id))
    with pytest.raises(NotFoundError, match="unknown archetype: wizard"):
        await creator(factory).execute(new_game(owner.id, archetype_id="wizard"))
    data = store.data
    assert (data.games, data.states, data.content, data.party, data.inventory) == (
        {},
        {},
        {},
        {},
        {},
    )


async def test_disabled_user_cannot_create() -> None:
    factory = memory_uow_factory()
    owner = await world(factory, owner=user(disabled=True))
    with pytest.raises(DomainError, match="account disabled"):
        await creator(factory).execute(new_game(owner.id))


@pytest.mark.parametrize(
    "update",
    [{"hero_name": "   "}, {"title": "x" * 61}, {"premise": "x" * 2001}, {"hero_name": ""}],
)
def test_new_game_validates_names_and_premise(update: dict[str, str]) -> None:
    owner = user().id
    with pytest.raises(ValidationError):
        NewGame(**(new_game(owner).model_dump() | update))


def test_new_game_strips_names() -> None:
    assert new_game(user().id).hero_name == "Mira"  # built from " Mira "


async def test_game_content_is_frozen_against_new_pack_versions() -> None:
    factory = memory_uow_factory()
    owner = await world(factory)
    publish = PublishPackVersion(factory, lambda: T0)
    await publish.execute(
        pack_files("child", extends="base", entries="[]", setting="", currency="marks")
    )
    game_id = await creator(factory).execute(new_game(owner.id, pack_id="child"))
    more = BASE_ENTRIES + "- {kind: skill, id: lore, attribute: wits}\n"
    await publish.execute(pack_files(entries=more, setting="# Changed", currency="gold"))
    await publish.execute(
        pack_files("child", extends="base", entries="[]", setting="", currency="thalers")
    )
    w = await LoadGameWorld(factory).execute(game_id, owner_id=owner.id)
    assert (w.game.currency, w.game.setting) == ("marks", "# A world")
    assert w.registry.find(Skill, "lore") is None
    assert [(c.pack_id, c.revision) for c in w.game.chain] == [("base", 1), ("child", 1)]


async def test_other_players_cannot_load_the_game() -> None:
    factory = memory_uow_factory()
    owner = await world(factory)
    game_id = await creator(factory).execute(new_game(owner.id))
    with pytest.raises(NotFoundError, match="unknown game"):
        await LoadGameWorld(factory).execute(game_id, owner_id=user().id)


@pytest.mark.docker
@pytest.mark.parametrize("uow_factory", ["sql"], indirect=True)
async def test_create_and_load_a_warhammer_game_in_postgres(
    uow_factory: UnitOfWorkFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    await install_builtin_packs(uow_factory, lambda: T0)
    owner = user()
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    started = time.perf_counter()
    game_id = await creator(uow_factory).execute(
        new_game(owner.id, pack_id="warhammer_fantasy", archetype_id="imperial_soldier")
    )
    created = time.perf_counter()
    w = await LoadGameWorld(uow_factory).execute(game_id, owner_id=owner.id)
    loaded = time.perf_counter()
    assert len(w.registry) == 1800
    assert w.party[0].archetype == "imperial_soldier"
    assert w.inventory == {"potion": 2}
    with capsys.disabled():
        print(f"\n  create {created - started:.2f}s, load {loaded - created:.2f}s")


async def test_a_chain_broken_by_a_parent_update_is_refused() -> None:
    factory = memory_uow_factory()
    owner = await world(factory)
    publish = PublishPackVersion(factory, lambda: T0)
    knight = (
        "- {kind: archetype, id: knight, attributes: {might: 3}, equipment: {main_hand: sword}}"
    )
    await publish.execute(pack_files("child", extends="base", entries=knight, setting=""))
    no_sword = BASE_ENTRIES.replace(
        "- {kind: item, id: sword, slot: main_hand, value: 10, attack: {source: slash, power: 4}}\n",
        "",
    )
    no_sword = no_sword.replace("  equipment: {main_hand: sword}\n", "")
    await publish.execute(pack_files(entries=no_sword))
    with pytest.raises(DomainError, match="pack child no longer resolves with its parents"):
        await creator(factory).execute(new_game(owner.id, pack_id="child", archetype_id="knight"))


async def test_new_game_queues_the_hero_picture() -> None:
    from taleweaver_server.application.pictures.making import PictureQueue

    factory = memory_uow_factory(store := MemoryStore())
    owner = await world(factory)
    game_id = await CreateGame(
        factory, lambda: T0, lambda: SEED, pictures=PictureQueue(lambda: T0)
    ).execute(new_game(owner.id))
    assert [j.key for j in store.data.jobs.values()] == [f"game/{game_id}/member/hero"]
    plain = memory_uow_factory(other := MemoryStore())
    await creator(plain).execute(new_game((await world(plain)).id))
    assert other.data.jobs == {}
