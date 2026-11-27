"""The play WebSocket: the Hello handshake, then messages both ways.

Close codes become reasons a player can read, and say whether trying again can help.
"""

from collections.abc import AsyncIterator, Awaitable
from dataclasses import dataclass
from typing import Protocol, Self
from uuid import UUID

from pydantic import ValidationError
from taleweaver_protocol import (
    CLOSE_BAD_HANDSHAKE,
    CLOSE_INCOMPATIBLE,
    CLOSE_NOT_FOUND,
    CLOSE_REPLACED,
    CLOSE_UNAUTHORIZED,
    PROTOCOL_VERSION,
    Action,
    Command,
    ErrorMessage,
    GearIntent,
    Hello,
    LevelUpIntent,
    ScreenIntent,
    ServerMessage,
    ShopIntent,
    Welcome,
    parse_server_message,
)
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from .server_check import normalize_server_url

OPEN_TIMEOUT_SECONDS = 10
NORMAL_CLOSES = frozenset({1000, 1001})


@dataclass(frozen=True)
class CloseReason:
    code: int | None
    message: str
    retry: bool


_FINAL: dict[int, str] = {
    CLOSE_REPLACED: "This game was opened somewhere else.",
    CLOSE_UNAUTHORIZED: "You were logged out. Please log in again.",
    CLOSE_NOT_FOUND: "This game no longer exists.",
    CLOSE_INCOMPATIBLE: 'This server needs a newer TaleWeaver. Run "taleweaver update".',
    CLOSE_BAD_HANDSHAKE: "The server didn't understand the client.",
}


def reason_for(code: int | None) -> CloseReason:
    if code in _FINAL:
        return CloseReason(code, _FINAL[code], retry=False)
    if code in NORMAL_CLOSES:
        return CloseReason(code, "The server closed the connection.", retry=True)
    return CloseReason(code, "Connection lost.", retry=True)


class OpenRefusedError(Exception):
    """The game couldn't be opened; `reason` says why and whether to retry."""

    def __init__(self, reason: CloseReason, server_message: str | None = None) -> None:
        super().__init__(reason.message)
        self.reason = reason
        self.server_message = server_message


class ConnectionLostError(Exception):
    """An open game's connection ended; `reason` says why and whether to retry."""

    def __init__(self, reason: CloseReason) -> None:
        super().__init__(reason.message)
        self.reason = reason


def play_url(base_url: str, game_id: UUID) -> str:
    base = normalize_server_url(base_url)
    scheme, rest = base.split("://", 1)
    return f"{'wss' if scheme == 'https' else 'ws'}://{rest}/api/v1/games/{game_id}/play"


def _close_code(error: ConnectionClosed) -> int | None:
    return error.rcvd.code if error.rcvd is not None else None


class PlayConnection:
    def __init__(self, ws: ClientConnection) -> None:
        self._ws = ws

    @classmethod
    async def open(
        cls, base_url: str, token: str, game_id: UUID, *, after_seq: int = 0
    ) -> tuple[Self, Welcome]:
        try:
            ws = await connect(
                play_url(base_url, game_id),
                additional_headers={"Authorization": f"Bearer {token}"},
                open_timeout=OPEN_TIMEOUT_SECONDS,
            )
        except (OSError, TimeoutError, InvalidHandshake, InvalidURI):
            raise OpenRefusedError(reason_for(None)) from None
        try:
            await ws.send(
                Hello(protocol_version=PROTOCOL_VERSION, after_seq=after_seq).model_dump_json()
            )
            first = parse_server_message(await ws.recv())
        except ConnectionClosed as e:
            raise OpenRefusedError(reason_for(_close_code(e))) from None
        except ValidationError:
            await ws.close()
            raise OpenRefusedError(reason_for(CLOSE_BAD_HANDSHAKE)) from None
        if isinstance(first, Welcome):
            return cls(ws), first
        server_message = first.message if isinstance(first, ErrorMessage) else None
        try:
            await ws.recv()  # the server closes right after its error
        except ConnectionClosed as e:
            raise OpenRefusedError(reason_for(_close_code(e)), server_message) from None
        await ws.close()
        raise OpenRefusedError(reason_for(CLOSE_BAD_HANDSHAKE), server_message)

    async def messages(self) -> AsyncIterator[ServerMessage]:
        """Every message the server sends; ends by raising ConnectionLostError with the reason."""
        try:
            async for raw in self._ws:
                try:
                    yield parse_server_message(raw)
                except ValidationError:
                    continue  # a message this client doesn't know: skip it
        except ConnectionClosed as e:
            raise ConnectionLostError(reason_for(_close_code(e))) from None
        raise ConnectionLostError(reason_for(self._ws.close_code))

    async def send(
        self,
        message: Action | Command | ScreenIntent | ShopIntent | GearIntent | LevelUpIntent,
    ) -> None:
        try:
            await self._ws.send(message.model_dump_json())
        except ConnectionClosed as e:
            raise ConnectionLostError(reason_for(_close_code(e))) from None

    async def close(self) -> None:
        await self._ws.close()


class ConnectionFactory(Protocol):
    """Opens a game's play connection; `after_seq` asks for the story the client missed."""

    def __call__(
        self, base_url: str, token: str, game_id: UUID, *, after_seq: int = 0
    ) -> Awaitable[tuple[PlayConnection, Welcome]]: ...
