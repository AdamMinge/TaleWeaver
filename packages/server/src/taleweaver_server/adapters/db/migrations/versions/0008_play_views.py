"""Play views: a roll line's tone, and the player's own notes.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("story_blocks", sa.Column("tone", sa.Text, nullable=True))
    op.create_table(
        "notes",
        sa.Column(
            "game_id",
            UUID(as_uuid=True),
            sa.ForeignKey("games.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("game_id", "number", name="pk_notes"),
    )


def downgrade() -> None:
    """Refuses while players have notes: downgrades never drop data casually."""
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT EXISTS (SELECT 1 FROM notes)")).scalar():
        raise RuntimeError("notes holds data: export or delete it before downgrading")
    op.drop_table("notes")
    op.drop_column("story_blocks", "tone")  # a colour hint only: losing it loses no story
