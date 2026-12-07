"""Pictures: generated art keyed by what it shows; jobs get a priority (batches wait).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "jobs", sa.Column("priority", sa.Integer, nullable=False, server_default=sa.text("0"))
    )
    op.create_table(
        "pictures",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("pack_id", sa.Text, nullable=True),
        sa.Column(
            "game_id",
            UUID(as_uuid=True),
            sa.ForeignKey("games.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("subject_id", sa.Text, nullable=False),
        sa.Column("prompt", sa.Text, nullable=False),
        sa.Column("negative", sa.Text, nullable=False),
        sa.Column("style_hash", sa.Text, nullable=False),
        sa.Column("seed", sa.BigInteger, nullable=False),
        sa.Column("remakes", sa.Integer, nullable=False),
        sa.Column("checkpoint", sa.Text, nullable=False),
        sa.Column("width", sa.Integer, nullable=False),
        sa.Column("height", sa.Integer, nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("(pack_id IS NULL) <> (game_id IS NULL)", name="ck_pictures_one_owner"),
    )
    op.create_index("ix_pictures_pack", "pictures", ["pack_id", "kind"])
    op.create_index("ix_pictures_game", "pictures", ["game_id"])


def downgrade() -> None:
    """Refuses while pictures are stored: they took GPU time to make (downgrades never drop
    data casually)."""
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT EXISTS (SELECT 1 FROM pictures)")).scalar():
        raise RuntimeError(
            "pictures holds generated art: DELETE FROM pictures first if you mean to lose it"
        )
    op.drop_table("pictures")
    op.drop_column("jobs", "priority")
