"""One live play connection per game (spec §10): a new connection takes over."""

from uuid import UUID

from fastapi import WebSocket
from taleweaver_protocol import CLOSE_REPLACED, Notice

REPLACED_TEXT = "This game was opened somewhere else."


class PlaySessions:
    def __init__(self) -> None:
        self._live: dict[UUID, WebSocket] = {}

    async def attach(self, game_id: UUID, ws: WebSocket) -> None:
        previous = self._live.get(game_id)
        self._live[game_id] = ws
        if previous is not None and previous is not ws:
            try:
                await previous.send_text(Notice(text=REPLACED_TEXT).model_dump_json())
                await previous.close(code=CLOSE_REPLACED)
            except RuntimeError:  # it was already closing
                pass

    def detach(self, game_id: UUID, ws: WebSocket) -> None:
        if self._live.get(game_id) is ws:
            del self._live[game_id]
