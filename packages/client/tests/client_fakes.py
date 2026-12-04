"""Stand-ins for the client's outside world: the REST API, the server check, the store."""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from taleweaver_client.api import ApiError
from taleweaver_client.config import Credentials, CredentialStore
from taleweaver_client.connection import CloseReason, OpenRefusedError
from taleweaver_client.server_check import ServerCheck
from taleweaver_client.services import ClientServices
from taleweaver_protocol import (
    ArchetypeInfo,
    GameSummary,
    InviteResponse,
    LoginRequest,
    NewGameRequest,
    PackInfo,
    SandboxGame,
    ScenarioInfo,
    TokenResponse,
    UserInfo,
    Welcome,
)

PASSWORD = "correct horse"
WHEN = datetime(2026, 11, 26, 12, tzinfo=UTC)


@dataclass
class FakeServer:
    """What the fake API knows: accounts, games, and which tokens are valid."""

    passwords: dict[str, str] = field(default_factory=lambda: {"mira": PASSWORD})
    invites: set[str] = field(default_factory=lambda: {"INVITE"})
    tokens: dict[str, str] = field(default_factory=dict)  # token -> username
    games: list[GameSummary] = field(default_factory=list)
    created: list[NewGameRequest] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    me_failures: list[ApiError] = field(default_factory=list)  # raised by the next me() calls
    admins: set[str] = field(default_factory=set)
    scenarios: list[ScenarioInfo] | None = None  # None: a server without test mode (404)
    started: list[str] = field(default_factory=list)
    failures: dict[str, ApiError] = field(default_factory=dict)  # call name -> raised once
    issued: int = 0
    pack_list: list[PackInfo] = field(
        default_factory=lambda: [
            PackInfo(pack_id="base", name="Base World", description="", builtin=True, revision=1)
        ]
    )

    def issue(self, username: str) -> TokenResponse:
        self.issued += 1  # never reused, even after a token is revoked
        token = f"tok-{username}-{self.issued}"
        self.tokens[token] = username
        return TokenResponse(
            token=token, user=UserInfo(id=uuid4(), username=username, role="player")
        )


class FakeApi:
    def __init__(self, server: FakeServer, base_url: str, token: str | None) -> None:
        self.server, self.base_url, self.token = server, base_url, token

    def _who(self) -> str:
        if self.token not in self.server.tokens:
            raise ApiError(401, "unauthorized", "not logged in")
        return self.server.tokens[self.token]

    async def login(self, username: str, password: str) -> TokenResponse:
        LoginRequest(username=username, password=password)  # the real client validates too
        if self.server.passwords.get(username) != password:
            raise ApiError(401, "unauthorized", "wrong username or password")
        return self.server.issue(username)

    async def redeem_invite(self, code: str, username: str, password: str) -> TokenResponse:
        if code not in self.server.invites:
            raise ApiError(401, "unauthorized", "invalid or expired invite")
        self.server.invites.discard(code)
        self.server.passwords[username] = password
        return self.server.issue(username)

    async def logout(self) -> None:
        self.server.calls.append("logout")
        self.server.tokens.pop(self.token or "", None)

    async def me(self) -> UserInfo:
        if self.server.me_failures:
            raise self.server.me_failures.pop(0)
        who = self._who()
        return UserInfo(
            id=uuid4(), username=who, role="admin" if who in self.server.admins else "player"
        )

    async def scenarios(self) -> list[ScenarioInfo]:
        who = self._who()
        if self.server.scenarios is None:
            raise ApiError(404, "not_found", "not found")
        if who not in self.server.admins:
            raise ApiError(403, "forbidden", "Admins only.")
        return list(self.server.scenarios)

    async def start_scenario(self, scenario_id: str) -> SandboxGame:
        await self.scenarios()
        self.server.started.append(scenario_id)
        info = next(s for s in self.server.scenarios or [] if s.id == scenario_id)
        game = GameSummary(
            id=uuid4(),
            title=info.title,
            pack_id="warhammer_fantasy",
            hero_name="Mira",
            hero_level=1,
            last_played_at=WHEN,
            status="active",
            sandbox=True,
        )
        return SandboxGame(game=game, command="" if info.opens == "fight" else f"/{info.opens} x")

    async def create_invite(self, role: str = "player") -> InviteResponse:
        return InviteResponse(code="NEW", expires_at=WHEN)

    async def packs(self) -> list[PackInfo]:
        self._who()
        if "packs" in self.server.failures:
            raise self.server.failures.pop("packs")
        return list(self.server.pack_list)

    async def archetypes(self, pack_id: str) -> list[ArchetypeInfo]:
        self._who()
        if "archetypes" in self.server.failures:
            raise self.server.failures.pop("archetypes")
        return [
            ArchetypeInfo(
                id="soldier",
                name="Soldier",
                attributes={"might": 4, "agility": 3},
                skills={},
                abilities=[],
            ),
            ArchetypeInfo(
                id="scout", name="Scout", attributes={"agility": 4}, skills={}, abilities=[]
            ),
        ]

    async def games(self) -> list[GameSummary]:
        self._who()
        if "games" in self.server.failures:
            raise self.server.failures.pop("games")
        return list(self.server.games)

    async def create_game(self, request: NewGameRequest) -> UUID:
        self._who()
        if not request.hero_name.strip():
            raise ApiError(422, "invalid_request", "the request is invalid")
        self.server.created.append(request)
        game = GameSummary(
            id=uuid4(),
            title=request.title,
            pack_id=request.pack_id,
            hero_name=request.hero_name,
            hero_level=1,
            last_played_at=WHEN,
            status="active",
        )
        self.server.games.append(game)
        return game.id

    async def archive_game(self, game_id: UUID) -> None:
        self._who()
        if "archive_game" in self.server.failures:
            raise self.server.failures.pop("archive_game")
        self.server.games = [g for g in self.server.games if g.id != game_id]


def a_game(title: str = "Drowned Road") -> GameSummary:
    return GameSummary(
        id=uuid4(),
        title=title,
        pack_id="base",
        hero_name="Mira",
        hero_level=2,
        last_played_at=WHEN,
        status="active",
    )


def fake_services(
    tmp_path: Path, server: FakeServer, credentials: Credentials | None = None
) -> ClientServices:
    store = CredentialStore(tmp_path / "credentials.json")
    if credentials is not None:
        store.save(credentials)

    async def no_connection(base: str, token: str, game_id: UUID, *, after_seq: int = 0):  # type: ignore[no-untyped-def]
        raise OpenRefusedError(CloseReason(None, "No play connection in this test.", retry=False))

    return ClientServices(
        store=store,
        api_factory=lambda base, token: FakeApi(server, base, token),  # type: ignore[arg-type,return-value]
        connection_factory=no_connection,
        check_server=lambda url: ServerCheck(True, "Connected to TaleWeaver 0.1.0."),
    )


class FakeConnection:
    """A play connection playing a script: messages, then (optionally) a lost connection."""

    def __init__(self, script: list[object]) -> None:
        self.queue: asyncio.Queue[object] = asyncio.Queue()
        for item in script:
            self.queue.put_nowait(item)
        self.sent: list[object] = []
        self.closed = False

    async def messages(self):  # type: ignore[no-untyped-def]
        while True:
            item = await self.queue.get()
            if isinstance(item, BaseException):
                raise item
            yield item

    async def send(self, message: object) -> None:
        self.sent.append(message)

    async def close(self) -> None:
        self.closed = True


def welcome_for(game: GameSummary) -> Welcome:
    return Welcome(game=game, currency="gold")


def scripted_factory(game: GameSummary, attempts: list[object]):  # type: ignore[no-untyped-def]
    """Each open takes the next attempt: a FakeConnection, or an exception to raise."""
    opened: list[object] = []

    async def factory(base: str, token: str, game_id: UUID, *, after_seq: int = 0):  # type: ignore[no-untyped-def]
        attempt = attempts.pop(0)
        opened.append(attempt)
        factory.after_seqs.append(after_seq)  # type: ignore[attr-defined]
        if isinstance(attempt, BaseException):
            raise attempt
        return attempt, welcome_for(game)

    factory.opened = opened  # type: ignore[attr-defined]
    factory.after_seqs = []  # type: ignore[attr-defined]
    return factory
