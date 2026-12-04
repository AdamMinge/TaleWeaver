"""Everything the app needs from the outside world, in one value (tests pass fakes)."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from taleweaver_protocol import (
    ArchetypeInfo,
    GameSummary,
    InviteResponse,
    NewGameRequest,
    PackInfo,
    Role,
    SandboxGame,
    ScenarioInfo,
    TokenResponse,
    UserInfo,
)

from .api import ApiClient
from .config import CredentialStore, default_store
from .connection import ConnectionFactory, PlayConnection
from .server_check import ServerCheck, check_server


class Api(Protocol):
    """The REST calls the app makes (ApiClient is the real one)."""

    async def login(self, username: str, password: str) -> TokenResponse: ...
    async def redeem_invite(self, code: str, username: str, password: str) -> TokenResponse: ...
    async def logout(self) -> None: ...
    async def me(self) -> UserInfo: ...
    async def create_invite(self, role: Role = "player") -> InviteResponse: ...
    async def packs(self) -> list[PackInfo]: ...
    async def archetypes(self, pack_id: str) -> list[ArchetypeInfo]: ...
    async def games(self) -> list[GameSummary]: ...
    async def create_game(self, request: NewGameRequest) -> UUID: ...
    async def archive_game(self, game_id: UUID) -> None: ...
    async def scenarios(self) -> list[ScenarioInfo]: ...
    async def start_scenario(self, scenario_id: str) -> SandboxGame: ...


@dataclass(frozen=True)
class ClientServices:
    store: CredentialStore
    api_factory: Callable[[str, str | None], Api]  # (server URL, token)
    connection_factory: ConnectionFactory
    check_server: Callable[[str], ServerCheck]


def default_services() -> ClientServices:
    return ClientServices(
        store=default_store(),
        api_factory=ApiClient,
        connection_factory=PlayConnection.open,
        check_server=check_server,
    )
