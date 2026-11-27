"""TaleWeaver wire protocol: messages shared by server and client."""

from importlib.metadata import version as _dist_version

from .auth import (
    InviteRequest,
    InviteResponse,
    LoginRequest,
    RedeemInviteRequest,
    Role,
    TokenResponse,
    UserInfo,
)
from .catalog import ArchetypeInfo, PackInfo
from .errors import ErrorResponse
from .games import CreatedResponse, GameOptionsInfo, GameSummary, NewGameRequest
from .health import HealthResponse
from .play import (
    CLOSE_BAD_HANDSHAKE,
    CLOSE_INCOMPATIBLE,
    CLOSE_NOT_FOUND,
    CLOSE_REPLACED,
    CLOSE_UNAUTHORIZED,
    Action,
    ClientMessage,
    Command,
    ErrorMessage,
    Hello,
    NarrationChunk,
    Notice,
    Panel,
    ServerMessage,
    StatusLine,
    StoryBlock,
    StoryKind,
    Tone,
    TurnDone,
    Welcome,
    parse_client_message,
    parse_server_message,
)
from .version import PROTOCOL_VERSION, is_compatible

__version__ = _dist_version("taleweaver-protocol")

__all__ = [
    "CLOSE_BAD_HANDSHAKE",
    "CLOSE_INCOMPATIBLE",
    "CLOSE_NOT_FOUND",
    "CLOSE_REPLACED",
    "CLOSE_UNAUTHORIZED",
    "PROTOCOL_VERSION",
    "Action",
    "ArchetypeInfo",
    "ClientMessage",
    "Command",
    "CreatedResponse",
    "ErrorMessage",
    "ErrorResponse",
    "GameOptionsInfo",
    "GameSummary",
    "HealthResponse",
    "Hello",
    "InviteRequest",
    "InviteResponse",
    "LoginRequest",
    "NarrationChunk",
    "NewGameRequest",
    "Notice",
    "PackInfo",
    "Panel",
    "RedeemInviteRequest",
    "Role",
    "ServerMessage",
    "StatusLine",
    "StoryBlock",
    "StoryKind",
    "TokenResponse",
    "Tone",
    "TurnDone",
    "UserInfo",
    "Welcome",
    "__version__",
    "is_compatible",
    "parse_client_message",
    "parse_server_message",
]
