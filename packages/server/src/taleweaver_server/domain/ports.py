"""Ports: what the application needs from storage and the outside world (Protocols)."""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from types import TracebackType
from typing import Any, Protocol, Self
from uuid import UUID

from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import ContentEntry
from taleweaver_engine.registry import Registry

from .browse import BrowsePage, BrowseTable
from .memory import Fact, Job, JobKind, JobStatus, MemoryDoc
from .models import (
    AuditEntry,
    AuthToken,
    Game,
    GameFacts,
    GameOptions,
    GameSort,
    GameState,
    GameStatus,
    Invite,
    JobCounts,
    NewBlock,
    Note,
    PackSummary,
    PackVersion,
    StoredBlock,
    UsageRecord,
    User,
    UserRole,
    UserSort,
)
from .pictures import Picture, PictureData, PictureKind, PictureRequest
from .plan import TurnRecord
from .sandbox import Scenario
from .world import Entity, EntityKind, EntityStatus

Clock = Callable[[], datetime]
SeedSource = Callable[[], int]


class PasswordHasher(Protocol):
    """Slow on purpose: implementations must not block the event loop."""

    async def hash(self, password: str) -> str: ...
    async def verify(self, stored: str, password: str) -> bool:
        """False on a mismatch or an unreadable stored hash (never raises)."""
        ...


class UserRepository(Protocol):
    async def add(self, user: User) -> None: ...
    async def get(self, id: UUID) -> User | None: ...
    async def by_username(self, username: str) -> User | None: ...
    async def search(
        self, text: str, role: UserRole | None, sort: UserSort, limit: int, offset: int
    ) -> list[User]:
        """Users whose name holds `text` (any case, as plain text), of `role` if given."""
        ...

    async def list(self) -> list[User]:
        """Every user, by username."""
        ...

    async def count(self, text: str, role: UserRole | None) -> int: ...

    async def delete(self, id: UUID) -> None:
        """The user and everything that is theirs: games, tokens, spend, the invites they
        made (one they used stays, unlinked). Raises DomainError for someone in the audit
        log or the settings' history: what an admin did keeps its name."""
        ...

    # Single-field updates: concurrent admin changes to one user never undo each other.
    async def set_disabled(self, id: UUID, disabled: bool) -> None: ...
    async def set_role(self, id: UUID, role: UserRole) -> None: ...
    async def set_password_hash(self, id: UUID, password_hash: str) -> None: ...
    async def set_limits(self, id: UUID, daily: Decimal | None, monthly: Decimal | None) -> None:
        """None: the server's default."""
        ...


class PackRepository(Protocol):
    async def add_version(self, version: PackVersion) -> None: ...
    async def get_version(self, id: UUID) -> PackVersion | None: ...
    async def latest_published(self, pack_id: str) -> PackVersion | None: ...
    async def next_revision(self, pack_id: str) -> int: ...
    async def list_packs(self) -> list[PackSummary]:
        """Packs with a published version, each at its latest published revision."""
        ...

    async def versions(self, pack_id: str | None) -> list[PackVersion]:
        """Every version (drafts too), newest first; None: every pack's."""
        ...

    async def set_published(self, id: UUID, name: str, description: str) -> None:
        """A draft goes live; the pack takes its name and description."""
        ...

    async def delete_draft(self, id: UUID) -> bool:
        """Removes an unpublished version; False for a published or unknown one."""
        ...


class GameRepository(Protocol):
    async def add(self, game: Game, state: GameState) -> None: ...
    async def get(self, id: UUID) -> Game | None: ...
    async def list_for_owner(self, owner_id: UUID) -> list[Game]: ...
    async def get_state(self, id: UUID) -> GameState: ...
    async def save_state(self, state: GameState) -> None: ...
    async def touch(self, id: UUID, at: datetime) -> None: ...
    async def set_status(self, id: UUID, status: GameStatus) -> None: ...
    async def set_options(self, id: UUID, options: GameOptions) -> None: ...
    async def recent(self, limit: int) -> list[Game]:
        """Every owner's games, most recently played first, archived ones left out."""
        ...

    async def search(  # noqa: PLR0913 - the filters, the page and the order
        self,
        status: GameStatus | None,
        owner_id: UUID | None,
        text: str,
        limit: int,
        offset: int,
        *,
        sort: GameSort = "recent",
    ) -> list[Game]:
        """Games most recently played first (or `sort`); `text` is found in the title, any
        case."""
        ...

    async def count(self, status: GameStatus | None, owner_id: UUID | None, text: str) -> int:
        """How many games `search` finds in all."""
        ...

    async def facts(self, ids: Sequence[UUID]) -> dict[UUID, GameFacts]:
        """Each game's owner, hero and turn, in one go (unknown ids are left out)."""
        ...

    async def active_owners(self, since: datetime) -> int:
        """How many players have played a game since `since`."""
        ...

    async def delete(self, id: UUID) -> None:
        """The game and everything it owns; its usage stays, with no game."""
        ...


class ContentRepository(Protocol):
    """A game's frozen content: the pack snapshot plus what the GM made during play."""

    async def add_snapshot(self, game_id: UUID, entries: Iterable[ContentEntry]) -> None: ...
    async def add_generated(self, game_id: UUID, entry: ContentEntry) -> None: ...
    async def registry(self, game_id: UUID) -> Registry: ...
    async def entry(self, game_id: UUID, kind: str, id: str) -> tuple[ContentEntry, bool] | None:
        """One entry of the game's content, and whether the GM made it (not the pack)."""
        ...


class PartyRepository(Protocol):
    async def add(
        self, game_id: UUID, sheet: CharacterSheet, *, position: int, is_hero: bool
    ) -> None: ...
    async def members(self, game_id: UUID) -> list[CharacterSheet]: ...
    async def hero(self, game_id: UUID) -> CharacterSheet: ...
    async def save(self, game_id: UUID, sheet: CharacterSheet) -> None: ...
    async def remove(self, game_id: UUID, character_id: str) -> None:
        """Raises DomainError for the hero, who never leaves the party."""
        ...


class InventoryRepository(Protocol):
    async def counts(self, game_id: UUID) -> dict[str, int]: ...
    async def change(self, game_id: UUID, item_id: str, delta: int) -> int: ...


class TokenRepository(Protocol):
    async def add(self, token: AuthToken) -> None: ...
    async def by_hash(self, token_hash: str) -> AuthToken | None: ...
    async def touch(self, id: UUID, at: datetime) -> None: ...
    async def delete(self, id: UUID) -> None: ...
    async def delete_for_user(self, user_id: UUID) -> None: ...


class InviteRepository(Protocol):
    async def add(self, invite: Invite) -> None: ...
    async def by_hash(self, code_hash: str) -> Invite | None: ...
    async def mark_used(self, id: UUID, user_id: UUID, at: datetime) -> None:
        """Raises DomainError("invite already used") when someone used it first."""
        ...

    async def open(self, now: datetime) -> list[Invite]:
        """Unused invites that haven't expired, newest first."""
        ...

    async def revoke(self, id: UUID) -> bool:
        """Removes an unused invite; False for a used or unknown one."""
        ...


class NoteRepository(Protocol):
    async def add(self, game_id: UUID, text: str, at: datetime) -> Note:
        """Numbered after the highest current note: the caller holds the game lock."""
        ...

    async def list(self, game_id: UUID) -> list[Note]: ...
    async def delete(self, game_id: UUID, number: int) -> bool: ...


class UsageRepository(Protocol):
    async def add(self, record: UsageRecord) -> None: ...
    async def spent(self, user_id: UUID, since: datetime) -> Decimal: ...
    async def spent_all(self, since: datetime) -> Decimal:
        """What every user's calls since `since` cost."""
        ...

    async def for_game(self, game_id: UUID) -> Decimal: ...
    async def spent_by_user(self, user_ids: Sequence[UUID], since: datetime) -> dict[UUID, Decimal]:
        """Each of these users' spend since `since`; users who spent nothing are left out."""
        ...

    async def daily(self, since: datetime, user_id: UUID | None = None) -> dict[date, Decimal]:
        """Spend per UTC day since `since` (one user's, or everyone's); empty days left out."""
        ...

    async def top_users(self, since: datetime, limit: int) -> list[tuple[UUID, Decimal]]:
        """The biggest spenders since `since`, biggest first."""
        ...

    async def records(self, game_id: UUID, since: datetime) -> list[UsageRecord]:
        """A game's model calls since a moment, oldest first."""
        ...


class StoryRepository(Protocol):
    async def append(
        self, game_id: UUID, turn: int, blocks: Sequence[NewBlock], at: datetime
    ) -> list[StoredBlock]:
        """Numbered from last_seq + 1: the caller holds the game lock."""
        ...

    async def after(self, game_id: UUID, after_seq: int, limit: int = 200) -> list[StoredBlock]:
        """The last `limit` blocks with a higher seq, oldest first."""
        ...

    async def last_seq(self, game_id: UUID) -> int: ...
    async def page(self, game_id: UUID, limit: int, offset: int) -> list[StoredBlock]:
        """Newest first."""
        ...

    async def search(self, game_id: UUID, words: Sequence[str], limit: int) -> list[StoredBlock]:
        """Blocks containing every word (any case), newest first."""
        ...


class EntityRepository(Protocol):
    async def get(self, game_id: UUID, id: str) -> Entity | None: ...
    async def put(self, entity: Entity) -> None:
        """Insert, or replace the entity with that id."""
        ...

    async def list(
        self,
        game_id: UUID,
        *,
        kinds: Collection[EntityKind] | None = None,
        status: EntityStatus | None = None,
    ) -> list[Entity]:
        """Ordered by the turn they appeared in, then by id."""
        ...


class TurnRepository(Protocol):
    async def add(self, turn: TurnRecord) -> None: ...
    async def last(self, game_id: UUID) -> TurnRecord | None: ...
    async def recent(self, game_id: UUID, n: int) -> list[TurnRecord]:
        """The last `n` turns, oldest first."""
        ...

    async def set_narration(self, game_id: UUID, number: int, narration: str) -> None: ...
    async def page(self, game_id: UUID, limit: int, offset: int) -> list[TurnRecord]:
        """Newest first."""
        ...


class MemoryRepository(Protocol):
    async def add_fact(self, fact: Fact) -> None:
        """Store a fact and index it for search."""
        ...

    async def supersede(self, game_id: UUID, fact_id: UUID, by: Fact | None) -> bool:
        """Retire a current fact of this game (replaced by `by`, if given); False when it
        isn't one."""
        ...

    async def facts(self, game_id: UUID, *, subjects: Collection[str] | None = None) -> list[Fact]:
        """Current facts, oldest first."""
        ...

    async def add_summary(self, doc: MemoryDoc) -> None: ...
    async def summaries(self, game_id: UUID, limit: int) -> list[MemoryDoc]:
        """The newest `limit` scene summaries, oldest first."""
        ...

    async def unembedded(self, limit: int) -> list[MemoryDoc]: ...
    async def all_docs(self, game_id: UUID) -> list[MemoryDoc]:
        """Every memory doc of a game, oldest first (no embeddings)."""
        ...

    async def set_embedding(self, doc_id: UUID, vector: Sequence[float]) -> None: ...
    async def search(
        self,
        game_id: UUID,
        text: str,
        vector: Sequence[float] | None,
        *,
        limit: int,
        secrets: bool,
    ) -> list[MemoryDoc]:
        """Full-text and (when given) vector ranks, fused; secrets only when asked."""
        ...


class Embedder(Protocol):
    """Text to vectors of EMBED_DIM floats. Documents and search queries are embedded
    differently (retrieval models prefix queries)."""

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...
    async def embed_query(self, text: str) -> list[float]: ...
    async def warm(self) -> None:
        """Get ready ahead of the first call (load a model); never raises."""
        ...


class JobRepository(Protocol):
    async def enqueue(  # noqa: PLR0913 - a job's whole identity and schedule
        self,
        kind: JobKind,
        game_id: UUID | None,
        key: str,
        payload: Mapping[str, Any],
        run_after: datetime,
        *,
        reschedule: bool = False,
        priority: int = 0,
    ) -> None:
        """Add a job unless one with the same (kind, game, key) is unfinished; with
        `reschedule`, a queued one moves to `run_after`. A queued one asked for again takes
        the lower of the two priorities. Lower priorities run first."""
        ...

    async def claim(
        self, now: datetime, stale_before: datetime, kinds: Collection[JobKind] | None = None
    ) -> Job | None:
        """The due job of lowest priority, oldest first (or a running one not touched since
        `stale_before`), marked running with one more attempt; only of `kinds` if given."""
        ...

    async def cancel_queued(self, kind: JobKind, key_prefix: str, min_priority: int) -> int:
        """Remove queued jobs of `kind` whose key starts with `key_prefix` and whose
        priority is at least `min_priority`; running ones finish. How many went."""
        ...

    async def unfinished(self, kind: JobKind, key_prefix: str) -> list[str]:
        """The keys of queued or running jobs of `kind` starting with `key_prefix`, sorted."""
        ...

    async def failed(self, kind: JobKind, key_prefix: str) -> list[Job]:
        """For each key starting with `key_prefix`, its newest job of `kind` when that one
        gave up; by key."""
        ...

    async def get(self, id: UUID) -> Job | None: ...
    async def page(
        self, status: JobStatus | None, kind: JobKind | None, limit: int, offset: int
    ) -> list[Job]:
        """Jobs newest first, of `status` and `kind` if given."""
        ...

    async def count(self, status: JobStatus | None, kind: JobKind | None) -> int: ...
    async def requeue(self, id: UUID, now: datetime) -> bool:
        """A failed job is queued again with its attempts reset; False for any other."""
        ...

    async def remove(self, id: UUID) -> bool:
        """Removes a queued job; False for a running, finished or unknown one."""
        ...

    async def finish(self, id: UUID, now: datetime) -> None: ...
    async def retry(
        self, id: UUID, run_after: datetime, error: str, now: datetime, *, refund: bool = False
    ) -> None:
        """Queue it again; with `refund`, the attempt that was just claimed doesn't count."""
        ...

    async def give_up(self, id: UUID, error: str, now: datetime) -> None: ...
    async def counts(self, now: datetime) -> JobCounts: ...


class ImageGenerator(Protocol):
    """Makes pictures (WebP bytes). Raises ImagesUnavailableError when it can't be reached and
    ImageFailedError when it answers with an error or doesn't finish in time."""

    @property
    def checkpoint(self) -> str:
        """The model it draws with, kept on each picture."""
        ...

    async def generate(self, request: PictureRequest) -> bytes: ...
    async def ping(self) -> bool:
        """Reachable right now? Never raises."""
        ...


class PictureRepository(Protocol):
    async def get(self, key: str) -> PictureData | None: ...
    async def info(self, key: str) -> Picture | None:
        """The record without its bytes."""
        ...

    async def put(self, picture: Picture, data: bytes) -> None:
        """Store or replace; ValueError unless exactly one of pack_id and game_id is set."""
        ...

    async def for_pack(self, pack_id: str, kind: PictureKind | None) -> list[Picture]:
        """By key."""
        ...

    async def for_game(self, game_id: UUID) -> list[Picture]:
        """By key."""
        ...


class BrowseRepository(Protocol):
    async def rows(  # noqa: PLR0913 - the table, its filters, the page and the order
        self,
        table: BrowseTable,
        game_id: UUID | None,
        limit: int,
        offset: int,
        *,
        text: str = "",
        oldest: bool = False,
    ) -> BrowsePage:
        """A page of an allowed table, newest first (or oldest), scoped to a game when it
        has one, keeping rows where any shown column holds `text` (any case)."""
        ...

    async def count(self, table: BrowseTable, game_id: UUID | None, *, text: str = "") -> int:
        """How many rows `rows` would page through."""
        ...


class AuditRepository(Protocol):
    async def add(self, entry: AuditEntry) -> None: ...
    async def count(self) -> int: ...
    async def recent(self, limit: int, offset: int) -> list[AuditEntry]:
        """Newest first."""
        ...


class SettingsRepository(Protocol):
    """Server settings an admin changed: one JSON value per key."""

    async def all(self) -> dict[str, Any]: ...
    async def put(self, key: str, value: Any, at: datetime, by: UUID | None) -> None: ...
    async def delete(self, key: str) -> None:
        """No error when the key isn't set."""
        ...


class UnitOfWork(Protocol):
    """A transaction. Leaving the block without `commit()` rolls back what wasn't committed;
    `commit()` starts a new transaction and releases every lock taken so far.

    Take locks before writing: `lock_game` / `lock_pack` wait until no other unit of work
    holds that game or pack (re-entrant within one unit of work).
    """

    @property
    def users(self) -> UserRepository: ...
    @property
    def packs(self) -> PackRepository: ...
    @property
    def games(self) -> GameRepository: ...
    @property
    def content(self) -> ContentRepository: ...
    @property
    def party(self) -> PartyRepository: ...
    @property
    def inventory(self) -> InventoryRepository: ...
    @property
    def tokens(self) -> TokenRepository: ...
    @property
    def invites(self) -> InviteRepository: ...
    @property
    def usage(self) -> UsageRepository: ...
    @property
    def story(self) -> StoryRepository: ...
    @property
    def entities(self) -> EntityRepository: ...
    @property
    def turns(self) -> TurnRepository: ...
    @property
    def memory(self) -> MemoryRepository: ...
    @property
    def jobs(self) -> JobRepository: ...
    @property
    def pictures(self) -> PictureRepository: ...
    @property
    def notes(self) -> NoteRepository: ...
    @property
    def audit(self) -> AuditRepository: ...
    @property
    def browse(self) -> BrowseRepository: ...
    @property
    def settings(self) -> SettingsRepository: ...

    async def lock_game(self, game_id: UUID) -> None: ...
    async def lock_user(self, user_id: UUID) -> None:
        """Held until commit or rollback: one change at a time on this user's behalf."""
        ...

    async def lock_pack(self, pack_id: str) -> None: ...
    async def commit(self) -> None: ...
    async def __aenter__(self) -> Self: ...
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


UnitOfWorkFactory = Callable[[], UnitOfWork]


class ScenarioSource(Protocol):
    """Test mode's prepared scenarios (sorted by id)."""

    def all(self) -> list[Scenario]: ...
    def get(self, id: str) -> Scenario | None: ...
