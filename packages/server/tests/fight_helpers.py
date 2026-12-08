"""A fight arena on the in-memory store, for the fight tests."""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from builders import FakeClock, fixed_live, user
from fakes import MemoryStore, memory_uow_factory
from llm_fakes import ScriptedLLM
from pack_builders import FIGHT_ENTRIES, pack_files
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.stats import Attributes
from taleweaver_protocol import ServerMessage
from taleweaver_server.application.brain.fight_story import FightStory
from taleweaver_server.application.fight import (
    FightService,
    PendingFight,
    setup_fight,
)
from taleweaver_server.application.games import CreateGame, NewGame
from taleweaver_server.application.metering import CheckSpend
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.models import GameOptions
from taleweaver_server.domain.world import Entity, EntityKind
from taleweaver_server.entrypoints.wiring import model_access

MODELS = ("claude-opus-5-5", "claude-haiku-5-5")


@dataclass
class Sink:
    chunks: list[str] = field(default_factory=list)
    sent: list[ServerMessage] = field(default_factory=list)

    async def chunk(self, text: str) -> None:
        self.chunks.append(text)

    async def send(self, message: ServerMessage) -> None:
        self.sent.append(message)


@dataclass
class Arena:
    store: MemoryStore
    game_id: UUID
    owner_id: UUID
    service: FightService
    opening: Any = None  # the step `start` returned
    sink: Sink = field(default_factory=Sink)

    async def begin(
        self,
        *foes: tuple[str, str, bool],
        can_flee: bool = True,
        opened: bool = True,
        rating: str = "fair (60% win)",
    ) -> PendingFight:
        async with memory_uow_factory(self.store)() as uow:
            await uow.lock_game(self.game_id)
            state = await uow.games.get_state(self.game_id)
            registry = await uow.content.registry(self.game_id)
            fight = setup_fight(
                registry,
                await uow.party.members(self.game_id),
                await uow.inventory.counts(self.game_id),
                list(foes),
                state.dice,
                can_flee=can_flee,
                started_turn=state.turn,
                rating=rating,
                opened=opened,
            )
            self.opening = await self.service.start(uow, self.game_id, fight)
            await uow.commit()
        return fight

    async def pending(self) -> PendingFight | None:
        async with memory_uow_factory(self.store)() as uow:
            state = await uow.games.get_state(self.game_id)
        return PendingFight.model_validate(state.pending_fight) if state.pending_fight else None

    async def choose(self, label: str) -> Any:
        view = await self.service.view(self.game_id, self.owner_id)
        assert view is not None
        index = next(c.index for c in view.view.choices if c.label.startswith(label))
        return await self.service.act(self.game_id, self.owner_id, index, view.view.step, self.sink)

    async def until_over(self, label: str) -> Any:
        if self.opening is not None and self.opening.ended is not None:
            return self.opening  # the foes won before anyone could choose
        for _ in range(200):
            step = await self.choose(label)
            if step.ended is not None:
                return step
        raise AssertionError("the fight never ended")


async def arena(
    *, permadeath: bool = False, tactician: Any = None, llm: ScriptedLLM | None = None
) -> Arena:
    """A game with Mira and no opening; `llm` plays bosses and tells the aftermath."""
    store, clock = MemoryStore(), FakeClock()
    factory = memory_uow_factory(store)
    owner = user()
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    await PublishPackVersion(factory, clock).execute(pack_files(entries=FIGHT_ENTRIES))
    game_id = await CreateGame(factory, clock, lambda: 7).execute(
        NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
            options=GameOptions(permadeath=permadeath),
        )
    )
    if llm is not None:
        live = fixed_live(factory, models=MODELS)
        story = FightStory(
            factory,
            model_access(llm, factory, clock, live, CheckSpend(factory, clock, live)),
            clock,
        )
        service = FightService(
            factory, clock, tactician_for=story.tactician, aftermath=story.aftermath
        )
    else:
        tactician_for = (lambda u, g: tactician) if tactician is not None else None
        service = FightService(factory, clock, tactician_for=tactician_for)
    return Arena(store, game_id, owner.id, service)


async def add_companion(a: Arena, hp: int = 1) -> None:
    haske = CharacterSheet(id="haske", name="Haske", attributes=Attributes(), hp=hp)
    async with memory_uow_factory(a.store)() as uow:
        await uow.party.add(a.game_id, haske, position=1, is_hero=False)
        await uow.entities.put(
            Entity(
                game_id=a.game_id,
                id="haske",
                kind=EntityKind.PERSON,
                name="Haske",
                summary="a guide",
                sheet=haske,
                created_turn=0,
                updated_turn=0,
            )
        )
        await uow.commit()
