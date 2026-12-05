"""Starting a scenario builds a fresh test game in exactly the scenario's state."""

import asyncio
import copy
from typing import Any

import pytest
from builders import FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from taleweaver_server.adapters.packs.files import BUILTIN_PACKS_DIR, read_pack_dir
from taleweaver_server.adapters.sandbox.files import SCENARIOS_DIR, FileScenarios
from taleweaver_server.application.games import ListGames, world_in
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.sandbox import ListScenarios, StartScenario
from taleweaver_server.application.trade import merchants_here
from taleweaver_server.domain.errors import DomainError, ForbiddenError, NotFoundError
from taleweaver_server.domain.models import UserRole

SCENARIOS = FileScenarios(SCENARIOS_DIR)
_PACK = read_pack_dir(BUILTIN_PACKS_DIR / "warhammer_fantasy")  # read once per run


_PUBLISHED: list[MemoryStore] = []  # Warhammer published once; each test gets a copy


async def desk() -> Any:
    clock = FakeClock()
    if not _PUBLISHED:
        template = MemoryStore()
        await PublishPackVersion(memory_uow_factory(template), clock).execute(_PACK, builtin=True)
        _PUBLISHED.append(template)
    store = MemoryStore(data=copy.deepcopy(_PUBLISHED[0].data))
    factory = memory_uow_factory(store)
    admin, player = user("root", role=UserRole.ADMIN), user("mira")
    async with factory() as uow:
        await uow.users.add(admin)
        await uow.users.add(player)
        await uow.commit()
    start = StartScenario(factory, clock, lambda: 7, SCENARIOS)
    return factory, admin, player, start


@pytest.mark.slow
@pytest.mark.parametrize("scenario_id", [s.id for s in SCENARIOS.all()])
async def test_every_scenario_builds(scenario_id: str) -> None:
    factory, admin, _, start = await desk()
    scenario = SCENARIOS.get(scenario_id)
    assert scenario is not None
    game_id = await start.execute(admin, scenario_id)
    async with factory() as uow:
        world = await world_in(uow, game_id, admin.id)
    assert world.game.options.sandbox == scenario_id and world.game.title == scenario.title
    assert dict(world.inventory) == scenario.inventory and world.state.coins == scenario.coins
    hero = next(m for m in world.party if m.id == "hero")
    assert (hero.level, hero.attribute_points, hero.skill_points) == (
        scenario.hero.level,
        scenario.hero.attribute_points,
        scenario.hero.skill_points,
    )
    assert [m.name for m in world.party] == [scenario.hero.name] + [
        c.name for c in scenario.companions
    ]
    if scenario.opens.fight is not None:
        fight = world.state.pending_fight
        assert fight is not None and len(fight["foes"]) == len(scenario.opens.fight.foes)
        assert fight["rating"]
    if scenario.merchant is not None:
        assert [m.id for m in merchants_here(world)] == [scenario.merchant.id]


async def test_starting_again_replaces_only_that_scenarios_game() -> None:
    factory, admin, _, start = await desk()
    first = await start.execute(admin, "fight_two_wolves")
    await start.execute(admin, "shop_haggle")
    again = await start.execute(admin, "fight_two_wolves")
    async with factory() as uow:
        games = await uow.games.list_for_owner(admin.id)
    assert sorted(g.options.sandbox for g in games) == ["fight_two_wolves", "shop_haggle"]
    assert first != again and again in {g.id for g in games}


async def test_players_cannot_start_or_list() -> None:
    _, _, player, start = await desk()
    with pytest.raises(ForbiddenError):
        await start.execute(player, "fight_two_wolves")
    with pytest.raises(ForbiddenError):
        ListScenarios(SCENARIOS).execute(player)


async def test_an_unknown_scenario_is_not_found_and_admins_can_list() -> None:
    _, admin, _, start = await desk()
    with pytest.raises(NotFoundError):
        await start.execute(admin, "nope")
    assert [s.id for s in ListScenarios(SCENARIOS).execute(admin)] == [
        s.id for s in SCENARIOS.all()
    ]


async def test_test_games_are_hidden_from_game_lists() -> None:
    factory, admin, _, start = await desk()
    await start.execute(admin, "fight_two_wolves")
    assert await ListGames(factory).execute(admin.id) == []


class One:
    def __init__(self, scenario: Any) -> None:
        self.scenario = scenario

    def all(self) -> list[Any]:
        return [self.scenario]

    def get(self, id: str) -> Any:
        return self.scenario if id == self.scenario.id else None


async def start_one(**hero: object) -> None:
    from taleweaver_server.domain.sandbox import Scenario

    factory, admin, _, _ = await desk()
    bad = Scenario.model_validate(
        {
            "id": "bad",
            "title": "Bad",
            "summary": "bad",
            "pack": "warhammer_fantasy",
            "hero": {"archetype": "imperial_soldier", "name": "Mira", **hero},
            "opens": {"camp": True},
        }
    )
    await StartScenario(factory, FakeClock(), lambda: 7, One(bad)).execute(admin, "bad")


async def test_hp_above_the_maximum_is_refused() -> None:
    with pytest.raises(DomainError, match="more HP than its maximum"):
        await start_one(hp=999)


async def test_equipment_must_fit_its_slot() -> None:
    with pytest.raises(DomainError, match="healing_draught doesn't go in main_hand"):
        await start_one(equipment={"main_hand": "healing_draught"})


@pytest.mark.docker
@pytest.mark.slow
@pytest.mark.parametrize("uow_factory", ["sql"], indirect=True)
async def test_start_scenario_in_postgres(uow_factory: Any) -> None:
    from taleweaver_server.entrypoints.bootstrap import install_builtin_packs

    await install_builtin_packs(uow_factory, FakeClock())
    admin = user("root", role=UserRole.ADMIN)
    async with uow_factory() as uow:
        await uow.users.add(admin)
        await uow.commit()
    start = StartScenario(uow_factory, FakeClock(), lambda: 7, SCENARIOS)
    await asyncio.gather(  # two starts at once (a double Enter) leave one game
        start.execute(admin, "shop_haggle"), start.execute(admin, "shop_haggle")
    )
    async with uow_factory() as uow:
        shops = [
            g
            for g in await uow.games.list_for_owner(admin.id)
            if g.options.sandbox == "shop_haggle"
        ]
    assert len(shops) == 1
    first = await start.execute(admin, "fight_two_wolves")
    again = await start.execute(admin, "fight_two_wolves")
    async with uow_factory() as uow:
        games = await uow.games.list_for_owner(admin.id)
        state = await uow.games.get_state(again)
    assert [g.id for g in games if g.options.sandbox == "fight_two_wolves"] == [again]
    assert first != again
    assert state.pending_fight is not None  # the fight scenario's game, stored with its fight
