"""One live play connection per game (spec §10): a new connection takes over.

Turns send through `PlaySessions.send`, which reaches whichever socket is attached to the
game at that moment: a turn outlives the connection that asked for it.
"""

import logging
from uuid import UUID

from fastapi import WebSocket
from pydantic import BaseModel
from taleweaver_protocol import CLOSE_REPLACED, NarrationChunk, Notice, ServerMessage

REPLACED_TEXT = "This game was opened somewhere else."
log = logging.getLogger(__name__)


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
            except Exception:  # closing, closed, or its client already gone
                log.debug("the previous connection to game %s was already gone", game_id)

    def detach(self, game_id: UUID, ws: WebSocket) -> None:
        if self._live.get(game_id) is ws:
            del self._live[game_id]

    async def send(self, game_id: UUID, message: BaseModel) -> None:
        """To the game's current socket, if any; a socket that just died is not an error."""
        ws = self._live.get(game_id)
        if ws is None:
            return
        try:
            await ws.send_text(message.model_dump_json())
        except Exception:  # closed or closing: the client resyncs when it reconnects
            log.debug("could not deliver a message to game %s", game_id)


class SessionSink:
    """A turn's output, delivered to whichever connection has the game."""

    def __init__(self, sessions: PlaySessions, game_id: UUID) -> None:
        self._sessions, self._game_id = sessions, game_id

    async def chunk(self, text: str) -> None:
        await self._sessions.send(self._game_id, NarrationChunk(text=text))

    async def send(self, message: ServerMessage) -> None:
        await self._sessions.send(self._game_id, message)
