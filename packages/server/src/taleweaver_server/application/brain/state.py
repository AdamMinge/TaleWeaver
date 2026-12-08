"""A game's working copy for one turn: what Resolve changes and Record writes back."""

from dataclasses import dataclass
from uuid import UUID

from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.dice import Dice
from taleweaver_engine.registry import Registry

from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import Game, GameState
from taleweaver_server.domain.ports import UnitOfWork
from taleweaver_server.domain.world import Entity

from ..fight import PendingFight


@dataclass(frozen=True)
class WorldChanges:
    """What a turn changed, ready to write."""

    sheets: list[CharacterSheet]  # members to save, those who joined included
    joined: list[str]
    left: list[str]
    inventory: dict[str, int]  # deltas, never zero
    entities: list[Entity]  # new or changed
    state: GameState  # with the dice, clock, location, coins and turn number


@dataclass
class TurnState:
    game: Game
    state: GameState
    registry: Registry
    party: dict[str, CharacterSheet]  # in party order, the hero first
    inventory: dict[str, int]
    entities: dict[str, Entity]
    dice: Dice
    number: int  # this turn's number
    fight: PendingFight | None = None  # a fight this turn starts (Record stores it)
    fate: str = ""  # what the player spent luck to make true this turn ("" for none)
    fate_answer: str = ""  # "accepted" or "refused" once the GM answered

    @classmethod
    async def load(cls, uow: UnitOfWork, game_id: UUID, number: int) -> "TurnState":
        game = await uow.games.get(game_id)
        if game is None:
            raise NotFoundError("game", game_id)
        state = await uow.games.get_state(game_id)
        return cls(
            game=game,
            state=state,
            registry=await uow.content.registry(game_id),
            party={s.id: s for s in await uow.party.members(game_id)},
            inventory=dict(await uow.inventory.counts(game_id)),
            entities={e.id: e for e in await uow.entities.list(game_id)},
            dice=Dice.restore(state.dice),
            number=number,
        )

    def copy(self) -> "TurnState":
        """An independent copy whose dice continue exactly where these would."""
        return TurnState(
            game=self.game,
            state=self.state,
            registry=self.registry,
            party=dict(self.party),
            inventory=dict(self.inventory),
            entities=dict(self.entities),
            dice=Dice.restore(self.dice.snapshot()),
            number=self.number,
            fight=self.fight,
            fate=self.fate,
            fate_answer=self.fate_answer,
        )

    @property
    def hero_id(self) -> str:
        return next(iter(self.party))

    def party_level(self) -> int:
        return max(sheet.level for sheet in self.party.values())

    def changes(self, since: "TurnState") -> WorldChanges:
        items = self.inventory.keys() | since.inventory.keys()
        deltas = {i: self.inventory.get(i, 0) - since.inventory.get(i, 0) for i in sorted(items)}
        return WorldChanges(
            sheets=[s for id, s in self.party.items() if since.party.get(id) != s],
            joined=[id for id in self.party if id not in since.party],
            left=[id for id in since.party if id not in self.party],
            inventory={i: d for i, d in deltas.items() if d},
            entities=[e for id, e in self.entities.items() if since.entities.get(id) != e],
            state=self.state.model_copy(update={"dice": self.dice.snapshot(), "turn": self.number}),
        )
