"""Memory: facts, the searchable memory docs (full-text and vectors), the game's memory
cursor and recap, and the job queue the worker runs.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import VECTOR
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBED_DIM = 384  # frozen here: a migration never follows later code changes
_STATE = (
    ("memory_next", sa.Integer, "1"),
    ("memory_failures", sa.Integer, "0"),
    ("recap", sa.Text, "''"),
    ("recap_turn", sa.Integer, "-1"),
    ("recap_shown_turn", sa.Integer, "-1"),
)


def _game_id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "game_id", UUID(as_uuid=True), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )


def upgrade() -> None:
    for name, type_, default in _STATE:
        op.add_column(
            "game_state", sa.Column(name, type_, nullable=False, server_default=sa.text(default))
        )
    op.create_table(
        "facts",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        _game_id(),
        sa.Column("subject_id", sa.Text, nullable=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("secret", sa.Boolean, nullable=False),
        sa.Column("created_turn", sa.Integer, nullable=False),
        sa.Column("superseded_by", UUID(as_uuid=True), nullable=True),
    )
    op.create_index("ix_facts_game", "facts", ["game_id"])
    op.create_table(
        "memory_docs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        _game_id(),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("fact_id", UUID(as_uuid=True), nullable=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("secret", sa.Boolean, nullable=False),
        sa.Column("turn_from", sa.Integer, nullable=False),
        sa.Column("turn_to", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tsv", TSVECTOR, sa.Computed("to_tsvector('simple', text)", persisted=True)),
        sa.Column("embedding", VECTOR(EMBED_DIM), nullable=True),
    )
    op.create_index("ix_memory_docs_game", "memory_docs", ["game_id", "kind"])
    op.create_index("ix_memory_docs_tsv", "memory_docs", ["tsv"], postgresql_using="gin")
    op.create_index(
        "ix_memory_docs_embedding",
        "memory_docs",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_table(
        "jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column(
            "game_id",
            UUID(as_uuid=True),
            sa.ForeignKey("games.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status in ('queued', 'running', 'done', 'failed')", name="ck_jobs_status"
        ),
    )
    op.create_index("ix_jobs_due", "jobs", ["status", "run_after"])
    op.create_index(
        "ux_jobs_pending",
        "jobs",
        ["kind", sa.text("coalesce(game_id::text, '')"), "key"],
        unique=True,
        postgresql_where=sa.text("status in ('queued', 'running')"),
    )


def downgrade() -> None:
    """Refuses while games remember anything: downgrades never drop data casually."""
    conn = op.get_bind()
    for table in ("facts", "memory_docs"):
        if conn.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar():
            raise RuntimeError(f"{table} holds data: export or delete it before downgrading")
    op.drop_table("jobs")  # work in flight is re-created by the next turns
    op.drop_table("memory_docs")
    op.drop_table("facts")
    for name, _, _ in reversed(_STATE):
        op.drop_column("game_state", name)
