"""Domain models: users, pack versions, games and their state. Frozen; stored as rows/JSONB."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from taleweaver_engine.economy.rewards import RewardTables
from taleweaver_engine.packs import PackFiles
from taleweaver_engine.packs.manifest import PackManifest
from taleweaver_protocol import RollView, StoryKind, Tone

from .llm import LLMUsage


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class UserRole(StrEnum):
    PLAYER = "player"
    ADMIN = "admin"


class User(_Model):
    id: UUID
    username: str
    role: UserRole
    password_hash: str | None
    disabled: bool = False
    created_at: datetime
    daily_limit_usd: Decimal | None = None  # None: the server's default
    monthly_limit_usd: Decimal | None = None


class PackFilesModel(_Model):
    """A pack's texts as stored (the engine's PackFiles, as a model)."""

    manifest: str
    entries: dict[str, str]
    setting: str = ""

    @classmethod
    def from_pack_files(cls, files: PackFiles) -> "PackFilesModel":
        return cls(manifest=files.manifest, entries=dict(files.entries), setting=files.setting)

    def to_pack_files(self) -> PackFiles:
        return PackFiles(manifest=self.manifest, entries=dict(self.entries), setting=self.setting)


class PackVersion(_Model):
    id: UUID
    pack_id: str
    revision: int = Field(ge=1)
    manifest_version: int
    name: str
    description: str
    checksum: str
    files: PackFilesModel
    builtin: bool
    published: bool
    created_at: datetime

    @classmethod
    def new(  # noqa: PLR0913 - a version's whole identity
        cls,
        manifest: PackManifest,
        files: PackFiles,
        *,
        checksum: str,
        revision: int,
        published: bool,
        builtin: bool,
        now: datetime,
    ) -> "PackVersion":
        return cls(
            id=uuid4(),
            pack_id=manifest.id,
            revision=revision,
            manifest_version=manifest.version,
            name=manifest.name,
            description=manifest.description,
            checksum=checksum,
            files=PackFilesModel.from_pack_files(files),
            builtin=builtin,
            published=published,
            created_at=now,
        )


class PackSummary(_Model):
    pack_id: str
    name: str
    description: str
    builtin: bool
    latest_revision: int


class ChainLink(_Model):
    pack_id: str
    revision: int


class GameStatus(StrEnum):
    ACTIVE = "active"
    ENDED = "ended"
    ARCHIVED = "archived"


class RollFrequency(StrEnum):
    FEW = "few"
    NORMAL = "normal"
    MANY = "many"


class GameOptions(_Model):
    narration_language: str = "English"
    suggestions: bool = True
    rolls: RollFrequency = RollFrequency.NORMAL
    permadeath: bool = False
    main_model: str = ""  # set by an admin for this game only ("": the server's)
    cheap_model: str = ""
    sandbox: str = ""  # a test game: the scenario it was built from ("": a real game)


class Game(_Model):
    id: UUID
    owner_id: UUID
    title: str
    premise: str
    pack_version_id: UUID
    chain: tuple[ChainLink, ...]
    setting: str
    currency: str
    rewards: RewardTables
    options: GameOptions
    status: GameStatus = GameStatus.ACTIVE
    created_at: datetime
    last_played_at: datetime


GameSort = Literal["recent", "oldest", "title"]  # recent: last played first
UserSort = Literal["name", "newest", "oldest"]  # newest: joined most recently first


class GameFacts(_Model):
    """What a list of games shows beside the game itself, read in one query."""

    owner: str
    hero: str
    turn: int


class GameClock(_Model):
    day: int = Field(ge=1)
    hour: int = Field(ge=0, le=23)


LUCK_MAX = 3  # luck points a party holds at most (and starts with)


class GameState(_Model):
    game_id: UUID
    dice: dict[str, Any]
    clock: GameClock
    location_id: str | None = None
    turn: int = 0
    coins: int = Field(ge=0)
    pending_fight: dict[str, Any] | None = None
    haggles: dict[str, dict[str, int]] = {}
    memory_next: int = 1  # the first turn no memory pass has read yet
    memory_failures: int = 0  # memory passes failed in a row
    recap: str = ""  # "Previously: …", prepared while the game was idle
    recap_turn: int = -1  # the turn the recap was written after
    recap_shown_turn: int = -1
    luck: int = Field(default=LUCK_MAX, ge=0, le=LUCK_MAX)  # points to spend on dice or fate
    lucky: bool = False  # the next roll spends a point: two dice, the better kept


TokenScope = Literal["play", "admin"]


class AuthToken(_Model):
    """A login token, stored only as its HMAC. An admin-panel sign-in has its own scope:
    it never works in play, and a play token never opens the admin panel."""

    id: UUID
    user_id: UUID
    token_hash: str
    created_at: datetime
    last_used_at: datetime
    scope: TokenScope = "play"


class Invite(_Model):
    """A single-use invite code (stored only as its HMAC) that creates an account."""

    id: UUID
    code_hash: str
    role: UserRole
    created_by: UUID
    created_at: datetime
    expires_at: datetime
    used_by: UUID | None = None
    used_at: datetime | None = None


class UsageRecord(_Model):
    """One model call: who caused it, which model answered, the tokens and the dollars."""

    id: UUID
    user_id: UUID
    game_id: UUID | None
    role: str
    provider: str
    model: str
    usage: LLMUsage
    cost_usd: Decimal
    created_at: datetime


class NewBlock(_Model):
    """A story line about to be stored (it gets its seq when appended)."""

    kind: StoryKind
    text: str
    speaker: str | None = None
    tone: Tone | None = None  # rolls: how it went
    speaker_ref: str | None = None  # whose portrait: "member/<id>" or "entity/<id>"
    roll: RollView | None = None  # rolls: the dice


class Note(_Model):
    """The player's own note: the GM never sees these."""

    game_id: UUID
    number: int  # 1, 2, 3 … per game; a note keeps its number
    text: str
    created_at: datetime


class StoredBlock(_Model):
    game_id: UUID
    seq: int  # 1, 2, 3 … per game, in the order things happened
    turn: int
    kind: StoryKind
    text: str
    speaker: str | None
    created_at: datetime
    tone: Tone | None = None
    speaker_ref: str | None = None
    roll: RollView | None = None


class AuditEntry(_Model):
    """One admin action: who, what, on whom, and a little detail (never a secret)."""

    id: UUID
    at: datetime
    admin_id: UUID
    action: str  # "invite", "create_user", "disable_user", "enable_user", ...
    target: str  # a username, or an invite's role
    detail: dict[str, Any] = {}


class JobCounts(_Model):
    """The job queue at a glance."""

    queued: int
    running: int
    failed: int
    oldest_queued_seconds: int  # how overdue the oldest due job is (0: none is due)
