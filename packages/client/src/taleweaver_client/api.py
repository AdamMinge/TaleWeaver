"""The server's REST API, with errors a player can read."""

from types import TracebackType
from typing import Any, Self, TypeVar
from uuid import UUID

import httpx
from pydantic import TypeAdapter, ValidationError
from taleweaver_protocol import (
    ArchetypeInfo,
    CreatedResponse,
    ErrorResponse,
    GameSummary,
    InviteRequest,
    InviteResponse,
    LoginRequest,
    NewGameRequest,
    PackInfo,
    RedeemInviteRequest,
    Role,
    SandboxGame,
    ScenarioInfo,
    TokenResponse,
    UserInfo,
)

from .server_check import normalize_server_url

API_PREFIX = "/api/v1"
T = TypeVar("T")


class ApiError(Exception):
    """A request failed; `str(e)` is a sentence fit to show the player."""

    def __init__(self, status: int | None, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class ApiClient:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 10.0,
        _http: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = normalize_server_url(base_url)
        self.token = token
        self._http = _http or httpx.AsyncClient(
            base_url=self.base_url + API_PREFIX, transport=transport, timeout=timeout
        )

    def with_token(self, token: str | None) -> "ApiClient":
        """The same connection settings, speaking as someone else."""
        return ApiClient(self.base_url, token, _http=self._http)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(
        self, method: str, path: str, expect: TypeAdapter[T] | None, body: Any = None
    ) -> T | None:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        json = body.model_dump(mode="json") if body is not None else None
        try:
            response = await self._http.request(method, path, json=json, headers=headers)
        except httpx.HTTPError:
            raise ApiError(None, "unreachable", f"Cannot reach {self.base_url}.") from None
        if response.is_error:
            raise _error_from(response)
        if expect is None:
            return None
        try:
            return expect.validate_json(response.content)
        except ValidationError:
            raise ApiError(
                response.status_code, "bad_response", "The server sent something unexpected."
            ) from None

    async def _get(self, path: str, expect: TypeAdapter[T]) -> T:
        result = await self._request("GET", path, expect)
        assert result is not None
        return result

    async def _post(self, path: str, body: Any, expect: TypeAdapter[T]) -> T:
        result = await self._request("POST", path, expect, body)
        assert result is not None
        return result

    async def login(self, username: str, password: str) -> TokenResponse:
        return await self._post(
            "/auth/login", LoginRequest(username=username, password=password), _TOKEN
        )

    async def redeem_invite(self, code: str, username: str, password: str) -> TokenResponse:
        body = RedeemInviteRequest(code=code, username=username, password=password)
        return await self._post("/auth/redeem-invite", body, _TOKEN)

    async def logout(self) -> None:
        await self._request("POST", "/auth/logout", None)

    async def me(self) -> UserInfo:
        return await self._get("/me", _USER)

    async def create_invite(self, role: Role = "player") -> InviteResponse:
        return await self._post("/invites", InviteRequest(role=role), _INVITE)

    async def packs(self) -> list[PackInfo]:
        return await self._get("/packs", _PACKS)

    async def archetypes(self, pack_id: str) -> list[ArchetypeInfo]:
        return await self._get(f"/packs/{pack_id}/archetypes", _ARCHETYPES)

    async def games(self) -> list[GameSummary]:
        return await self._get("/games", _GAMES)

    async def create_game(self, request: NewGameRequest) -> UUID:
        return (await self._post("/games", request, _CREATED)).id

    async def archive_game(self, game_id: UUID) -> None:
        await self._request("DELETE", f"/games/{game_id}", None)

    async def scenarios(self) -> list[ScenarioInfo]:
        """Test mode's scenarios (admins; 403 for players, 404 on a server before 1.9)."""
        return await self._get("/sandbox/scenarios", _SCENARIOS)

    async def start_scenario(self, scenario_id: str) -> SandboxGame:
        started = await self._request("POST", f"/sandbox/scenarios/{scenario_id}", _SANDBOX_GAME)
        assert started is not None  # a 201 always has its body
        return started


def _present[V](value: V | None) -> V:
    """A parsed body is never None for these calls; an empty JSON `null` is unexpected."""
    if value is None:
        raise ApiError(None, "bad_response", "The server sent something unexpected.")
    return value


def _error_from(response: httpx.Response) -> ApiError:
    status = response.status_code
    try:
        error = ErrorResponse.model_validate_json(response.content)
    except ValidationError:
        return ApiError(status, "http_error", f"The server answered {status}.")
    return ApiError(status, error.code, error.message)


_TOKEN = TypeAdapter(TokenResponse)
_USER = TypeAdapter(UserInfo)
_INVITE = TypeAdapter(InviteResponse)
_PACKS = TypeAdapter(list[PackInfo])
_SCENARIOS = TypeAdapter(list[ScenarioInfo])
_SANDBOX_GAME = TypeAdapter(SandboxGame)
_ARCHETYPES = TypeAdapter(list[ArchetypeInfo])
_GAMES = TypeAdapter(list[GameSummary])
_CREATED = TypeAdapter(CreatedResponse)
