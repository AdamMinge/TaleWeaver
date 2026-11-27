"""What the play connection answers without the GM: panels, the backlog, and a placeholder
reply when no model is configured."""

from uuid import UUID

from taleweaver_protocol import ServerMessage, StoryBlock, TurnDone

from taleweaver_server.domain.models import NewBlock
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory

from .views import story_block

PLACEHOLDER = "The game master isn't here yet — they arrive in a later update."


class PlayCommands:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def placeholder_reply(self, game_id: UUID, text: str) -> list[ServerMessage]:
        """Until the GM arrives: the action and a placeholder line, both stored."""
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            state = await uow.games.get_state(game_id)
            stored = await uow.story.append(
                game_id,
                state.turn,
                [NewBlock(kind="player", text=text), NewBlock(kind="system", text=PLACEHOLDER)],
                self._clock(),
            )
            await uow.commit()
        return [*(story_block(b) for b in stored), TurnDone()]

    async def backlog(self, game_id: UUID, after_seq: int) -> list[StoryBlock]:
        """What a (re)connecting client missed: committed blocks after its last seq, oldest
        first. Read after the connection is attached, so a turn committing meanwhile reaches
        it through the session instead (the client skips seqs it already has)."""
        async with self._uow_factory() as uow:  # no game lock: never wait out a long turn
            stored = await uow.story.after(game_id, max(0, after_seq))
        return [story_block(b) for b in stored]
