"""Creating a game (a frozen copy of its pack, a hero, gear and a purse) and loading it."""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, StringConstraints
from taleweaver_engine.character import CharacterSheet, from_archetype, starting_inventory
from taleweaver_engine.content import Archetype
from taleweaver_engine.dice import Dice
from taleweaver_engine.packs import PackError
from taleweaver_engine.registry import Registry
from taleweaver_protocol import GameSummary

from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import (
    ChainLink,
    Game,
    GameClock,
    GameOptions,
    GameState,
    GameStatus,
)
from taleweaver_server.domain.ports import Clock, SeedSource, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import Entity

from .packs import resolve_latest
from .views import game_summary

if TYPE_CHECKING:
    from .pictures.making import PictureQueue

STARTING_COINS = 50  # a new party's purse (InfinityRoll's)
START_TIME = GameClock(day=1, hour=8)
HERO_ID = "hero"

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class NewGame(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    owner_id: UUID
    pack_id: str
    archetype_id: str
    hero_name: Name
    title: Name
    premise: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    options: GameOptions = GameOptions()


async def create_game_in(uow: UnitOfWork, new: NewGame, clock: Clock, seed: int) -> UUID:
    """A new game inside the caller's unit of work (it commits): the snapshot of its pack,
    the hero and the class's starting bag."""
    owner = await uow.users.get(new.owner_id)
    if owner is None:
        raise NotFoundError("user", new.owner_id)
    if owner.disabled:
        raise DomainError("account disabled")
    try:  # validated again: a parent may have changed since the pack was published
        chain, resolved = await resolve_latest(uow, new.pack_id, validate=True)
    except PackError as e:
        raise DomainError(
            f"pack {new.pack_id} no longer resolves with its parents: {e.errors[0]}"
        ) from e
    now = clock()
    game = Game(
        id=uuid4(),
        owner_id=owner.id,
        title=new.title,
        premise=new.premise,
        pack_version_id=chain[new.pack_id].id,
        chain=tuple(
            ChainLink(pack_id=ref.id, revision=chain[ref.id].revision) for ref in resolved.chain
        ),
        setting=resolved.setting,
        currency=resolved.currency,
        rewards=resolved.rewards,
        options=new.options,
        created_at=now,
        last_played_at=now,
    )
    state = GameState(
        game_id=game.id,
        dice=Dice(seed).snapshot(),
        clock=START_TIME,
        coins=STARTING_COINS,
    )
    await uow.games.add(game, state)
    await uow.content.add_snapshot(game.id, resolved.registry.entries())
    # Checked after the snapshot on purpose: a failure here must roll it all back.
    archetype = resolved.registry.find(Archetype, new.archetype_id)
    if archetype is None:
        raise NotFoundError("archetype", new.archetype_id)
    hero = from_archetype(archetype, HERO_ID, new.hero_name)
    await uow.party.add(game.id, hero, position=0, is_hero=True)
    for item_id, count in starting_inventory([archetype]).items():
        await uow.inventory.change(game.id, item_id, count)
    return game.id


class CreateGame:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        seed_source: SeedSource,
        *,
        pictures: "PictureQueue | None" = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._seed_source = seed_source
        self._pictures = pictures

    async def execute(self, new: NewGame) -> UUID:
        async with self._uow_factory() as uow:
            game_id = await create_game_in(uow, new, self._clock, self._seed_source())
            if self._pictures is not None:
                await self._pictures.member(uow, game_id, HERO_ID)
            await uow.commit()
        return game_id


@dataclass(frozen=True)
class GameWorld:
    game: Game
    state: GameState
    registry: Registry
    party: tuple[CharacterSheet, ...]
    inventory: Mapping[str, int]
    entities: tuple[Entity, ...] = ()  # people, places, leads: secret ones included


async def owned_game(uow: UnitOfWork, game_id: UUID, owner_id: UUID) -> Game:
    """The caller's own, unarchived game; anything else is 'unknown game' (no leak)."""
    game = await uow.games.get(game_id)
    if game is None or game.owner_id != owner_id or game.status == GameStatus.ARCHIVED:
        raise NotFoundError("game", game_id)
    return game


IN_A_FIGHT = "Not during a fight."
STORY_ENDED = "This story has ended."


async def world_in(uow: UnitOfWork, game_id: UUID, owner_id: UUID) -> GameWorld:
    """The whole game for its owner, read inside the caller's unit of work."""
    game = await owned_game(uow, game_id, owner_id)
    return GameWorld(
        game=game,
        state=await uow.games.get_state(game_id),
        registry=await uow.content.registry(game_id),
        party=tuple(await uow.party.members(game_id)),
        inventory=await uow.inventory.counts(game_id),
        entities=tuple(await uow.entities.list(game_id)),
    )


def closed_why(game: Game, state: GameState, *, in_a_fight: str = IN_A_FIGHT) -> str | None:
    """Why the game can't be changed now: it ended, or a fight is on (None: it can)."""
    if game.status == GameStatus.ENDED:
        return STORY_ENDED
    if state.pending_fight is not None:
        return in_a_fight
    return None


def closed_reason(world: GameWorld) -> str | None:
    """Why the party can't trade, change gear or level up now (None: they can)."""
    return closed_why(world.game, world.state)


class OwnedGame:
    """The caller's own game, or NotFoundError: a cheap check a connection repeats."""

    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, game_id: UUID, owner_id: UUID) -> Game:
        async with self._uow_factory() as uow:
            return await owned_game(uow, game_id, owner_id)


class ListGames:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, owner_id: UUID) -> list[GameSummary]:
        async with self._uow_factory() as uow:
            games = [
                g
                for g in await uow.games.list_for_owner(owner_id)
                if g.status != GameStatus.ARCHIVED and not g.options.sandbox  # test games hide
            ]
            return [game_summary(g, await uow.party.hero(g.id)) for g in games]


class ArchiveGame:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, game_id: UUID, owner_id: UUID) -> None:
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            await owned_game(uow, game_id, owner_id)
            await uow.games.set_status(game_id, GameStatus.ARCHIVED)
            await uow.commit()


class LoadGameWorld:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, game_id: UUID, *, owner_id: UUID) -> GameWorld:
        """The whole game for its owner; anyone else (or an archived game) is 'unknown game'."""
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)  # never read a turn half-committed
            return await world_in(uow, game_id, owner_id)


@asynccontextmanager
async def locked_world(
    uow_factory: UnitOfWorkFactory, game_id: UUID, owner_id: UUID, error: type[DomainError]
) -> AsyncIterator[tuple[UnitOfWork, GameWorld]]:
    """The screen services' first step: the game locked and loaded for its owner, refused
    with `error` while it can't be changed (it ended, or a fight is on). The caller commits."""
    async with uow_factory() as uow:
        await uow.lock_game(game_id)
        world = await world_in(uow, game_id, owner_id)
        if reason := closed_reason(world):
            raise error(reason)
        yield uow, world
