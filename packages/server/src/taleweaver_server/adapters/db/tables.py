"""The database schema as SQLAlchemy Core tables (kept equal to the migrations by a test)."""

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Computed,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID

from taleweaver_server.domain.memory import EMBED_DIM

metadata = MetaData()

TIMESTAMP = DateTime(timezone=True)

users = Table(
    "users",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("username", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("password_hash", Text, nullable=True),
    Column("disabled", Boolean, nullable=False, server_default=text("false")),
    Column("created_at", TIMESTAMP, nullable=False),
    Column("daily_limit_usd", Numeric(10, 2), nullable=True),
    Column("monthly_limit_usd", Numeric(10, 2), nullable=True),
    CheckConstraint("role in ('player', 'admin')", name="ck_users_role"),
)
Index("uq_users_username_lower", func.lower(users.c.username), unique=True)

packs = Table(
    "packs",
    metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("builtin", Boolean, nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
)

pack_versions = Table(
    "pack_versions",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("pack_id", Text, ForeignKey("packs.id"), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("manifest_version", Integer, nullable=False),
    Column("checksum", Text, nullable=False),
    Column("files", JSONB, nullable=False),
    Column("published", Boolean, nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
    UniqueConstraint("pack_id", "revision", name="uq_pack_versions_revision"),
)

games = Table(
    "games",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("owner_id", UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True),
    Column("title", Text, nullable=False),
    Column("premise", Text, nullable=False),
    Column("pack_version_id", UUID(as_uuid=True), ForeignKey("pack_versions.id"), nullable=False),
    Column("chain", JSONB, nullable=False),
    Column("setting", Text, nullable=False),
    Column("currency", Text, nullable=False),
    Column("rewards", JSONB, nullable=False),
    Column("options", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
    Column("last_played_at", TIMESTAMP, nullable=False),
    CheckConstraint("status in ('active', 'ended', 'archived')", name="ck_games_status"),
)

game_content = Table(
    "game_content",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("seq", BigInteger, Identity(), nullable=False),
    Column("kind", Text, nullable=False),
    Column("entry_id", Text, nullable=False),
    Column("data", JSONB, nullable=False),
    Column("generated", Boolean, nullable=False, server_default=text("false")),
    PrimaryKeyConstraint("game_id", "kind", "entry_id", name="pk_game_content"),
)

game_state = Table(
    "game_state",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), primary_key=True
    ),
    Column("dice", JSONB, nullable=False),
    Column("day", Integer, nullable=False),
    Column("hour", Integer, nullable=False),
    Column("location_id", Text, nullable=True),
    Column("turn", Integer, nullable=False),
    Column("coins", Integer, nullable=False),
    Column("pending_fight", JSONB, nullable=True),
    Column("haggles", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("memory_next", Integer, nullable=False, server_default=text("1")),
    Column("memory_failures", Integer, nullable=False, server_default=text("0")),
    Column("recap", Text, nullable=False, server_default=text("''")),
    Column("recap_turn", Integer, nullable=False, server_default=text("-1")),
    Column("recap_shown_turn", Integer, nullable=False, server_default=text("-1")),
    Column("luck", Integer, nullable=False, server_default=text("3")),
    Column("lucky", Boolean, nullable=False, server_default=text("false")),
    CheckConstraint("hour between 0 and 23", name="ck_game_state_hour"),
    CheckConstraint("day >= 1", name="ck_game_state_day"),
    CheckConstraint("coins >= 0", name="ck_game_state_coins"),
)

party_members = Table(
    "party_members",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("character_id", Text, nullable=False),
    Column("position", Integer, nullable=False),
    Column("is_hero", Boolean, nullable=False),
    Column("sheet", JSONB, nullable=False),
    PrimaryKeyConstraint("game_id", "character_id", name="pk_party_members"),
)

inventory = Table(
    "inventory",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("item_id", Text, nullable=False),
    Column("count", Integer, nullable=False),
    PrimaryKeyConstraint("game_id", "item_id", name="pk_inventory"),
    CheckConstraint("count > 0", name="ck_inventory_count"),
)

auth_tokens = Table(
    "auth_tokens",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "user_id",
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("token_hash", Text, nullable=False, unique=True),
    Column("created_at", TIMESTAMP, nullable=False),
    Column("last_used_at", TIMESTAMP, nullable=False),
    Column("scope", Text, nullable=False, server_default=text("'play'")),
)

invites = Table(
    "invites",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("code_hash", Text, nullable=False, unique=True),
    Column("role", Text, nullable=False),
    Column("created_by", UUID(as_uuid=True), ForeignKey("users.id"), nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
    Column("expires_at", TIMESTAMP, nullable=False),
    Column("used_by", UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
    Column("used_at", TIMESTAMP, nullable=True),
    CheckConstraint("role in ('player', 'admin')", name="ck_invites_role"),
)

usage = Table(
    "usage",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    ),
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="SET NULL"), nullable=True
    ),
    Column("role", Text, nullable=False),
    Column("provider", Text, nullable=False),
    Column("model", Text, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cache_read_tokens", Integer, nullable=False),
    Column("cache_write_tokens", Integer, nullable=False),
    Column("cost_usd", Numeric(12, 6), nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
)
Index("ix_usage_user_created", usage.c.user_id, usage.c.created_at)
Index("ix_usage_game", usage.c.game_id)

story_blocks = Table(
    "story_blocks",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("seq", BigInteger, nullable=False),
    Column("turn", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("text", Text, nullable=False),
    Column("speaker", Text, nullable=True),
    Column("created_at", TIMESTAMP, nullable=False),
    Column("tone", Text, nullable=True),
    Column("speaker_ref", Text, nullable=True),
    Column("roll", JSONB, nullable=True),
    PrimaryKeyConstraint("game_id", "seq", name="pk_story_blocks"),
)

entities = Table(
    "entities",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("name", Text, nullable=False),
    Column("summary", Text, nullable=False),
    Column("secret", Boolean, nullable=False),
    Column("status", Text, nullable=False),
    Column("attitude", Text, nullable=True),
    Column("place_id", Text, nullable=True),
    Column("faction_id", Text, nullable=True),
    Column("steps", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("sheet", JSONB, nullable=True),
    Column("shop", JSONB, nullable=True),
    Column("created_turn", Integer, nullable=False),
    Column("updated_turn", Integer, nullable=False),
    PrimaryKeyConstraint("game_id", "id", name="pk_entities"),
)
Index("ix_entities_game_kind", entities.c.game_id, entities.c.kind)

turns = Table(
    "turns",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("number", Integer, nullable=False),
    Column("kind", Text, nullable=False),
    Column("player_input", Text, nullable=False),
    Column("plans", JSONB, nullable=False),
    Column("results", JSONB, nullable=False),
    Column("narration", Text, nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
    PrimaryKeyConstraint("game_id", "number", name="pk_turns"),
)

facts = Table(
    "facts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("subject_id", Text, nullable=True),
    Column("text", Text, nullable=False),
    Column("secret", Boolean, nullable=False),
    Column("created_turn", Integer, nullable=False),
    Column("superseded_by", UUID(as_uuid=True), nullable=True),
)
Index("ix_facts_game", facts.c.game_id)

memory_docs = Table(
    "memory_docs",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("kind", Text, nullable=False),
    Column("fact_id", UUID(as_uuid=True), nullable=True),
    Column("text", Text, nullable=False),
    Column("secret", Boolean, nullable=False),
    Column("turn_from", Integer, nullable=False),
    Column("turn_to", Integer, nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
    Column("tsv", TSVECTOR, Computed("to_tsvector('simple', text)", persisted=True)),
    Column("embedding", VECTOR(EMBED_DIM), nullable=True),
)
Index("ix_memory_docs_game", memory_docs.c.game_id, memory_docs.c.kind)
Index("ix_memory_docs_tsv", memory_docs.c.tsv, postgresql_using="gin")
# No approximate (HNSW) index: its scan filters by game only after picking candidates,
# so a game's hits could vanish. A game's docs are few: the game index plus an exact sort.

jobs = Table(
    "jobs",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("kind", Text, nullable=False),
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=True
    ),
    Column("key", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("run_after", TIMESTAMP, nullable=False),
    Column("last_error", Text, nullable=True),
    Column("created_at", TIMESTAMP, nullable=False),
    Column("updated_at", TIMESTAMP, nullable=False),
    Column("priority", Integer, nullable=False, server_default=text("0")),
    CheckConstraint("status in ('queued', 'running', 'done', 'failed')", name="ck_jobs_status"),
)
Index("ix_jobs_due", jobs.c.status, jobs.c.run_after)
Index(
    "ux_jobs_pending",
    jobs.c.kind,
    text("coalesce(game_id::text, '')"),
    jobs.c.key,
    unique=True,
    postgresql_where=jobs.c.status.in_(["queued", "running"]),
)

notes = Table(
    "notes",
    metadata,
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    ),
    Column("number", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
    PrimaryKeyConstraint("game_id", "number", name="pk_notes"),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("admin_id", UUID(as_uuid=True), ForeignKey("users.id"), nullable=False),
    Column("action", Text, nullable=False),
    Column("target", Text, nullable=False),
    Column("detail", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
)
Index("ix_audit_log_at", audit_log.c.at)

server_settings = Table(
    "server_settings",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("updated_by", UUID(as_uuid=True), ForeignKey("users.id"), nullable=True),
)

# Generated art, keyed by what it shows. Pack pictures are shared by the pack's games; a
# game's own go with it.
pictures = Table(
    "pictures",
    metadata,
    Column("key", Text, primary_key=True),
    Column("pack_id", Text, nullable=True),
    Column(
        "game_id", UUID(as_uuid=True), ForeignKey("games.id", ondelete="CASCADE"), nullable=True
    ),
    Column("kind", Text, nullable=False),
    Column("subject_id", Text, nullable=False),
    Column("prompt", Text, nullable=False),
    Column("negative", Text, nullable=False),
    Column("style_hash", Text, nullable=False),
    Column("seed", BigInteger, nullable=False),
    Column("remakes", Integer, nullable=False),
    Column("checkpoint", Text, nullable=False),
    Column("width", Integer, nullable=False),
    Column("height", Integer, nullable=False),
    Column("data", LargeBinary, nullable=False),
    Column("created_at", TIMESTAMP, nullable=False),
    CheckConstraint("(pack_id IS NULL) <> (game_id IS NULL)", name="ck_pictures_one_owner"),
)
Index("ix_pictures_pack", pictures.c.pack_id, pictures.c.kind)
Index("ix_pictures_game", pictures.c.game_id)
