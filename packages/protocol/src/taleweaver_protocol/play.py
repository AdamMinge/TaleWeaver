"""The play WebSocket: JSON text frames, discriminated by `type`."""

from typing import Annotated, Final, Literal

from pydantic import Field, StringConstraints, TypeAdapter

from ._base import WireModel
from .games import GameSummary

CLOSE_BAD_HANDSHAKE: Final = 4000  # the first frame wasn't a valid Hello
CLOSE_REPLACED: Final = 4001  # the game was opened on another connection
CLOSE_UNAUTHORIZED: Final = 4003
CLOSE_NOT_FOUND: Final = 4004
CLOSE_INCOMPATIBLE: Final = 4009  # protocol major versions differ

# --- client -> server ---------------------------------------------------------------


class Hello(WireModel):
    type: Literal["hello"] = "hello"
    protocol_version: str
    after_seq: int = 0  # resync: story blocks after this one


class Action(WireModel):
    """What the player does, in their own words."""

    type: Literal["action"] = "action"
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Command(WireModel):
    """A slash command the server answers with data (/party, /inv, ...)."""

    type: Literal["command"] = "command"
    name: str
    args: list[str] = Field(default_factory=list)


ClientMessage = Annotated[Hello | Action | Command, Field(discriminator="type")]

# --- server -> client ---------------------------------------------------------------


class Welcome(WireModel):
    type: Literal["welcome"] = "welcome"
    game: GameSummary
    currency: str


StoryKind = Literal["narration", "dialogue", "roll", "change", "system", "player"]
Tone = Literal["good", "mixed", "bad"]  # how a roll went, for colouring it


class StoryBlock(WireModel):
    type: Literal["story"] = "story"
    seq: int | None  # None: not stored (yet)
    kind: StoryKind
    text: str
    speaker: str | None = None
    tone: Tone | None = None


class NarrationChunk(WireModel):
    """Narration as it is written; the turn's stored blocks replace it when they arrive."""

    type: Literal["narration_chunk"] = "narration_chunk"
    text: str


class TurnDone(WireModel):
    type: Literal["turn_done"] = "turn_done"
    suggestions: list[str] = Field(default_factory=list)


class Panel(WireModel):
    """A side-panel view the server computed: a title and label/value rows."""

    type: Literal["panel"] = "panel"
    panel: str
    title: str
    rows: list[tuple[str, str]]


class StatusLine(WireModel):
    """The hero at a glance, computed by the server; the newest one is current."""

    type: Literal["status"] = "status"
    hero: str
    level: int
    hp: int
    max_hp: int
    mp: int
    max_mp: int
    coins: int
    currency: str
    day: int
    hour: int
    place: str  # "" when unknown or secret


class Notice(WireModel):
    type: Literal["notice"] = "notice"
    text: str


class ErrorMessage(WireModel):
    type: Literal["error"] = "error"
    code: str
    message: str


ServerMessage = Annotated[
    Welcome | StoryBlock | NarrationChunk | TurnDone | Panel | StatusLine | Notice | ErrorMessage,
    Field(discriminator="type"),
]

_CLIENT: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
_SERVER: TypeAdapter[ServerMessage] = TypeAdapter(ServerMessage)


def parse_client_message(raw: str | bytes) -> ClientMessage:
    return _CLIENT.validate_json(raw)


def parse_server_message(raw: str | bytes) -> ServerMessage:
    return _SERVER.validate_json(raw)
