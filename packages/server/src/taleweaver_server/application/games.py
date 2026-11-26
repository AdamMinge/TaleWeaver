"""Creating a game (a frozen copy of its pack, a hero, gear and a purse) and loading it."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, StringConstraints
from taleweaver_engine.character import CharacterSheet, from_archetype, starting_inventory
from taleweaver_engine.content import Archetype
from taleweaver_engine.dice import Dice
from taleweaver_engine.packs import PackError, load_pack, parse_manifest
from taleweaver_engine.registry import Registry

from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import (
    ChainLink,
    Game,
    GameClock,
    GameOptions,
    GameState,
)
from taleweaver_server.domain.ports import Clock, SeedSource, UnitOfWorkFactory

from .packs import published_chain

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


class CreateGame:
    def __init__(
        self, uow_factory: UnitOfWorkFactory, clock: Clock, seed_source: SeedSource
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._seed_source = seed_source

    async def execute(self, new: NewGame) -> UUID:
        async with self._uow_factory() as uow:
            owner = await uow.users.get(new.owner_id)
            if owner is None:
                raise NotFoundError("user", new.owner_id)
            if owner.disabled:
                raise DomainError("account disabled")
            top = await uow.packs.latest_published(new.pack_id)
            if top is None:
                raise NotFoundError("pack", new.pack_id)
            chain = {
                **await published_chain(uow, parse_manifest(top.files.manifest).extends),
                top.pack_id: top,
            }
            try:  # validated again: a parent may have changed since the pack was published
                resolved = load_pack(
                    new.pack_id, {i: v.files.to_pack_files() for i, v in chain.items()}
                )
            except PackError as e:
                raise DomainError(
                    f"pack {new.pack_id} no longer resolves with its parents: {e.errors[0]}"
                ) from e
            now = self._clock()
            game = Game(
                id=uuid4(),
                owner_id=owner.id,
                title=new.title,
                premise=new.premise,
                pack_version_id=top.id,
                chain=tuple(
                    ChainLink(pack_id=ref.id, revision=chain[ref.id].revision)
                    for ref in resolved.chain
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
                dice=Dice(self._seed_source()).snapshot(),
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
            await uow.commit()
        return game.id


@dataclass(frozen=True)
class GameWorld:
    game: Game
    state: GameState
    registry: Registry
    party: tuple[CharacterSheet, ...]
    inventory: Mapping[str, int]


class LoadGameWorld:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, game_id: UUID, *, owner_id: UUID) -> GameWorld:
        """The whole game for its owner; anyone else gets 'unknown game' (no leak)."""
        async with self._uow_factory() as uow:
            game = await uow.games.get(game_id)
            if game is None or game.owner_id != owner_id:
                raise NotFoundError("game", game_id)
            return GameWorld(
                game=game,
                state=await uow.games.get_state(game_id),
                registry=await uow.content.registry(game_id),
                party=tuple(await uow.party.members(game_id)),
                inventory=await uow.inventory.counts(game_id),
            )
