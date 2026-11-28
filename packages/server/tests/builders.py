"""Small builders for server tests."""

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from taleweaver_engine.economy.rewards import DEFAULT_REWARDS
from taleweaver_server.domain.models import (
    ChainLink,
    Game,
    GameClock,
    GameOptions,
    GameState,
    PackFilesModel,
    PackVersion,
    User,
    UserRole,
)

if TYPE_CHECKING:
    from taleweaver_server.application.settings import LiveSettings
    from taleweaver_server.domain.ports import UnitOfWorkFactory

T0 = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def user(username: str = "mira", role: UserRole = UserRole.PLAYER, **update: object) -> User:
    base = User(id=uuid4(), username=username, role=role, password_hash=None, created_at=T0)
    return base.model_copy(update=update)


def version(
    pack_id: str = "p", revision: int = 1, checksum: str = "c1", **update: object
) -> PackVersion:
    base = PackVersion(
        id=uuid4(),
        pack_id=pack_id,
        revision=revision,
        manifest_version=1,
        name=pack_id.title(),
        description="",
        checksum=checksum,
        files=PackFilesModel(manifest="id: x\n", entries={"a.yaml": "[]"}, setting="# S"),
        builtin=False,
        published=True,
        created_at=at(revision),
    )
    return base.model_copy(update=update)


def game(owner: UUID, pack_version: PackVersion, *, minutes: int = 0) -> Game:
    return Game(
        id=uuid4(),
        owner_id=owner,
        title="Drowned Road",
        premise="A missing caravan",
        pack_version_id=pack_version.id,
        chain=(ChainLink(pack_id=pack_version.pack_id, revision=pack_version.revision),),
        setting="# S",
        currency="crowns",
        rewards=DEFAULT_REWARDS,
        options=GameOptions(),
        created_at=at(minutes),
        last_played_at=at(minutes),
    )


def state(game_id: UUID, **update: object) -> GameState:
    base = GameState(
        game_id=game_id,
        dice={"version": 3, "internal": [1, 2, 3], "gauss": None},
        clock=GameClock(day=1, hour=8),
        coins=50,
    )
    return base.model_copy(update=update)


class FakeClock:
    """A clock tests move by hand."""

    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def fixed_live(
    factory: "UnitOfWorkFactory | None" = None,
    *,
    models: tuple[str, str] = ("claude-opus-5-5", "claude-haiku-5-5"),
    daily: str = "2.00",
    monthly: str = "20.00",
    window: int = 8,
    idle: int = 20,
) -> "LiveSettings":
    """Live settings at the server's defaults (refresh reads `factory`, if given)."""
    from decimal import Decimal

    from fakes import memory_uow_factory
    from taleweaver_server.application.metering import PRICES
    from taleweaver_server.application.settings import Defaults, LiveSettings

    defaults = Defaults(models, PRICES, Decimal(daily), Decimal(monthly), window, idle)
    return LiveSettings(factory or memory_uow_factory(), defaults)
