"""Test mode: an admin starts a prepared scenario and gets a fresh test game in exactly its
state — party, bag, coins, a merchant, a fight — to play by hand with no game master."""

from uuid import UUID

from taleweaver_engine.character import CharacterSheet, from_archetype, sheet_stats
from taleweaver_engine.content import Archetype, Creature, Item
from taleweaver_engine.dice import Dice
from taleweaver_engine.encounter import rate
from taleweaver_engine.registry import Registry

from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import GameOptions, User
from taleweaver_server.domain.ports import (
    Clock,
    ScenarioSource,
    SeedSource,
    UnitOfWork,
    UnitOfWorkFactory,
)
from taleweaver_server.domain.sandbox import FightOpens, Member, Scenario
from taleweaver_server.domain.world import Entity, EntityKind

from .admin import audit, require_admin
from .fight import FightService, setup_fight
from .games import NewGame, create_game_in

PLACE_ID = "proving-ground"
PLACE_NAME = "The Proving Ground"
RATING_RUNS = 40  # as a real fight's (brain/resolve.py)
RATING_SEEDS = 1_000_000


class ListScenarios:
    def __init__(self, source: ScenarioSource) -> None:
        self._source = source

    def execute(self, admin: User) -> list[Scenario]:
        require_admin(admin)
        return self._source.all()


class StartScenario:
    """A fresh test game for this scenario; the admin's earlier one for it is deleted."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        seed_source: SeedSource,
        source: ScenarioSource,
    ) -> None:
        self._uow_factory, self._clock = uow_factory, clock
        self._seed_source, self._source = seed_source, source

    async def execute(self, admin: User, scenario_id: str) -> UUID:
        require_admin(admin)
        scenario = self._source.get(scenario_id)
        if scenario is None:
            raise NotFoundError("scenario", scenario_id)
        async with self._uow_factory() as uow:
            for old in await uow.games.list_for_owner(admin.id):
                if old.options.sandbox == scenario_id:
                    await uow.lock_game(old.id)
                    await uow.games.delete(old.id)
            new = NewGame(
                owner_id=admin.id,
                pack_id=scenario.pack,
                archetype_id=scenario.hero.archetype,
                hero_name=scenario.hero.name,
                title=scenario.title,
                premise=scenario.summary,
                options=GameOptions(sandbox=scenario_id, suggestions=False),
            )
            game_id = await create_game_in(uow, new, self._clock, self._seed_source())
            await _furnish(uow, game_id, scenario)
            if scenario.opens.fight is not None:
                await self._start_fight(uow, game_id, scenario.opens.fight)
            await audit(
                uow, self._clock, admin, "start_scenario", scenario_id, {"game": str(game_id)}
            )
            await uow.commit()
        return game_id

    async def _start_fight(self, uow: UnitOfWork, game_id: UUID, opens: FightOpens) -> None:
        registry = await uow.content.registry(game_id)
        for foe in opens.foes:
            _known(registry, Creature, foe.creature)
        state = await uow.games.get_state(game_id)
        fight = setup_fight(
            registry,
            await uow.party.members(game_id),
            await uow.inventory.counts(game_id),
            [(foe.creature, foe.name, foe.boss) for foe in opens.foes],
            state.dice,
            can_flee=opens.can_flee,
            started_turn=state.turn,
            rating="",
        )
        seed = Dice.restore(state.dice).d(RATING_SEEDS, "fight_rating")
        rating = rate(
            fight.party, fight.foes, registry, fight.inventory, seed=seed, runs=RATING_RUNS
        )
        fight = fight.model_copy(update={"rating": str(rating)})
        # No tactician here: a test game never has a game master (bosses use the policy).
        await FightService(self._uow_factory, self._clock).start(uow, game_id, fight)


def _known(registry: Registry, kind: type, id: str) -> None:
    if registry.find(kind, id) is None:
        raise DomainError(f"the scenario names an unknown {kind.__name__.lower()}: {id}")


def _shaped(sheet: CharacterSheet, member: Member, registry: Registry) -> CharacterSheet:
    """The class's sheet at the scenario's level, points, hurt and gear — validated like
    any sheet, and checked against the engine: gear in its own slot, HP within the max."""
    update: dict[str, object] = {
        "level": member.level,
        "attribute_points": member.attribute_points,
        "skill_points": member.skill_points,
        "ability_picks": member.ability_picks,
        "hp": member.hp,
    }
    if member.equipment is not None:
        for slot, item_id in member.equipment.items():
            _known(registry, Item, item_id)
            if registry.get(Item, item_id).slot != slot:
                raise DomainError(f"{member.name}: {item_id} doesn't go in {slot}")
        update["equipment"] = dict(member.equipment)
    shaped = CharacterSheet.model_validate({**sheet.model_dump(), **update})
    if member.hp is not None and member.hp > sheet_stats(shaped, registry).max_hp:
        raise DomainError(f"{member.name} has more HP than its maximum")
    return shaped


async def _furnish(uow: UnitOfWork, game_id: UUID, scenario: Scenario) -> None:
    """The party, the bag, the coins, the place and the merchant, exactly as written."""
    registry = await uow.content.registry(game_id)
    hero = await uow.party.hero(game_id)
    await uow.party.save(game_id, _shaped(hero, scenario.hero, registry))
    for position, companion in enumerate(scenario.companions, start=1):
        archetype = registry.find(Archetype, companion.archetype)
        if archetype is None:
            raise NotFoundError("archetype", companion.archetype)
        sheet = _shaped(
            from_archetype(archetype, companion.id, companion.name), companion, registry
        )
        await uow.party.add(game_id, sheet, position=position, is_hero=False)
        await uow.entities.put(_person(game_id, companion.id, companion.name, sheet=sheet))
    for item_id, count in (await uow.inventory.counts(game_id)).items():
        await uow.inventory.change(game_id, item_id, -count)  # the scenario's bag, exactly
    for item_id, count in scenario.inventory.items():
        _known(registry, Item, item_id)
        await uow.inventory.change(game_id, item_id, count)
    await uow.entities.put(
        Entity(
            game_id=game_id,
            id=PLACE_ID,
            kind=EntityKind.PLACE,
            name=PLACE_NAME,
            summary="a quiet field kept for trying things out",
            created_turn=0,
            updated_turn=0,
        )
    )
    if (merchant := scenario.merchant) is not None:
        for item_id in merchant.stock:
            _known(registry, Item, item_id)
        await uow.entities.put(
            _person(game_id, merchant.id, merchant.name, summary="a merchant").model_copy(
                update={
                    "attitude": merchant.attitude,
                    "place_id": PLACE_ID,
                    "shop": dict(merchant.stock),
                }
            )
        )
    state = await uow.games.get_state(game_id)
    await uow.games.save_state(
        state.model_copy(update={"coins": scenario.coins, "location_id": PLACE_ID})
    )


def _person(
    game_id: UUID,
    id: str,
    name: str,
    *,
    summary: str = "a companion",
    sheet: CharacterSheet | None = None,
) -> Entity:
    return Entity(
        game_id=game_id,
        id=id,
        kind=EntityKind.PERSON,
        name=name,
        summary=summary,
        sheet=sheet,
        created_turn=0,
        updated_turn=0,
    )
