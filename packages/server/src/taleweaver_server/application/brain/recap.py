"""The "Previously:" recap: prepared by the worker once a game has been idle a while, and
shown once when the player comes back. Built only from what the party knows."""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from taleweaver_server.domain.llm import ChatMessage, LLMClient, Prompt, SystemBlock
from taleweaver_server.domain.memory import Job
from taleweaver_server.domain.models import NewBlock
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory

from ..games import owned_game
from ..jobs import Postpone
from ..metering import CheckSpend, SpendLimitError, day_start
from ..settings import LiveSettings
from ..views import story_block
from .game_master import TurnSink
from .prompts import recap_instructions
from .roles import RECAP

RECAP_SUMMARIES = 3
RECAP_TURNS = 2
MAX_RECAP = 1200
PREVIOUSLY = "Previously: "


class RecapReply(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str


def _tomorrow(now: datetime) -> datetime:
    return day_start(now) + timedelta(days=1)


class PrepareRecap:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        llm_for: Callable[[UUID, UUID], LLMClient],
        check_spend: CheckSpend,
        live: LiveSettings,
        clock: Clock,
    ) -> None:
        self._uow_factory, self._llm_for = uow_factory, llm_for
        self._check_spend, self._live, self._clock = check_spend, live, clock

    @property
    def _models(self) -> tuple[str, str]:
        return self._live.snapshot.models  # read per call: a change applies to the next one

    async def handle(self, job: Job) -> None:
        if job.game_id is not None:
            await self.execute(job.game_id)

    async def execute(self, game_id: UUID) -> bool:
        """Write the recap for the turn the game rests on; False when there's nothing to do."""
        now = self._clock()
        async with self._uow_factory() as uow:
            game = await uow.games.get(game_id)
            if game is None:
                return False
            idle_from = game.last_played_at + timedelta(minutes=self._live.snapshot.idle_minutes)
            if now < idle_from:
                raise Postpone(idle_from)
            state = await uow.games.get_state(game_id)
            if state.turn < 1 or state.recap_turn == state.turn:
                return False
            party = {sheet.id for sheet in await uow.party.members(game_id)}
            here = {state.location_id} if state.location_id else set()
            facts = [
                f.text
                for f in await uow.memory.facts(game_id, subjects=here | party)
                if not f.secret
            ]
            summaries = [
                d.text for d in await uow.memory.summaries(game_id, RECAP_SUMMARIES) if not d.secret
            ]
            last_turns = [t.narration for t in await uow.turns.recent(game_id, RECAP_TURNS)]
        try:
            await self._check_spend.execute(game.owner_id)
        except SpendLimitError:
            raise Postpone(_tomorrow(now)) from None
        message = (
            "## The story so far\n" + ("\n".join(summaries) or "(just begun)") + "\n\n"
            "## What the party knows here\n" + ("\n".join(f"- {f}" for f in facts) or "-") + "\n\n"
            "## The last turns\n" + "\n\n".join(last_turns) + "\n\nWrite the recap."
        )
        prompt = Prompt(
            (
                SystemBlock(recap_instructions(game.options)),
                SystemBlock(f"# The game: {game.title}\n\n{game.setting}", cache=True),
            ),
            (ChatMessage("user", message),),
        )
        llm = self._llm_for(game.owner_id, game_id)
        reply = await llm.structured(RECAP.call(self._live.models_for(game)), prompt, RecapReply)
        text = reply.value.text.strip()[:MAX_RECAP]
        if not text:
            return False
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            current = await uow.games.get_state(game_id)
            if current.turn != state.turn:  # played on meanwhile: the next idle spell redoes it
                return False
            update = {"recap": text, "recap_turn": state.turn}
            await uow.games.save_state(current.model_copy(update=update))
            await uow.commit()
        return True


class ShowRecap:
    """Greet a returning player with the prepared recap, once per turn reached."""

    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    @staticmethod
    def _due(recap: str, recap_turn: int, turn: int, shown: int) -> bool:
        return bool(recap) and recap_turn == turn and recap_turn > shown

    async def execute(self, game_id: UUID, owner_id: UUID, sink: TurnSink) -> bool:
        async with self._uow_factory() as uow:  # most connects have nothing to show:
            await owned_game(uow, game_id, owner_id)  # find out without the game lock
            s = await uow.games.get_state(game_id)
            if not self._due(s.recap, s.recap_turn, s.turn, s.recap_shown_turn):
                return False
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            s = await uow.games.get_state(game_id)
            if not self._due(s.recap, s.recap_turn, s.turn, s.recap_shown_turn):
                return False
            stored = await uow.story.append(
                game_id, s.turn, [NewBlock(kind="system", text=PREVIOUSLY + s.recap)], self._clock()
            )
            await uow.games.save_state(s.model_copy(update={"recap_shown_turn": s.turn}))
            await uow.commit()
        for block in stored:
            await sink.send(story_block(block))
        return True
