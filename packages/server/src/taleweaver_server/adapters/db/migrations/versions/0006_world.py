"""The world the GM keeps (entities) and the record of every turn.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _game_id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "game_id", UUID(as_uuid=True), sa.ForeignKey("games.id", ondelete="CASCADE"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "entities",
        _game_id(),
        sa.Column("id", sa.Text, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("summary", sa.Text, nullable=False),
        sa.Column("secret", sa.Boolean, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("attitude", sa.Text, nullable=True),
        sa.Column("place_id", sa.Text, nullable=True),
        sa.Column("sheet", JSONB, nullable=True),
        sa.Column("created_turn", sa.Integer, nullable=False),
        sa.Column("updated_turn", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("game_id", "id", name="pk_entities"),
    )
    op.create_index("ix_entities_game_kind", "entities", ["game_id", "kind"])
    op.create_table(
        "turns",
        _game_id(),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("player_input", sa.Text, nullable=False),
        sa.Column("plans", JSONB, nullable=False),
        sa.Column("results", JSONB, nullable=False),
        sa.Column("narration", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("game_id", "number", name="pk_turns"),
    )


def downgrade() -> None:
    """Refuses while games have a world or turns: downgrades never drop data casually."""
    conn = op.get_bind()
    for table in ("entities", "turns"):
        if conn.execute(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar():
            raise RuntimeError(f"{table} holds data: export or delete it before downgrading")
    op.drop_table("turns")
    op.drop_index("ix_entities_game_kind", table_name="entities")
    op.drop_table("entities")
