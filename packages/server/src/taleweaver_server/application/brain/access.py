"""The GM services' one way to a model: a metered client for a player's game, the spend
check before a call, and the models a game plays with (its own when an admin set them)."""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from taleweaver_server.domain.llm import LLMClient
from taleweaver_server.domain.models import Game

from ..metering import CheckSpend
from ..settings import LiveSettings

LLMFor = Callable[[UUID, UUID], LLMClient]  # (user, game) -> a metered client


@dataclass(frozen=True)
class ModelAccess:
    llm_for: LLMFor
    check_spend: CheckSpend
    live: LiveSettings

    def llm(self, owner_id: UUID, game_id: UUID) -> LLMClient:
        return self.llm_for(owner_id, game_id)

    async def check(self, owner_id: UUID) -> None:
        """The spend limit: raises SpendLimitError when this player's budget is used up."""
        await self.check_spend.execute(owner_id)

    def models(self, game: Game) -> tuple[str, str]:
        """(main, cheap), read per call: a settings change applies to the next one."""
        return self.live.models_for(game)
