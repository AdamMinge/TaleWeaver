"""Story blocks remember whose portrait goes with a line, and a roll's dice.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("story_blocks", sa.Column("speaker_ref", sa.Text, nullable=True))
    op.add_column("story_blocks", sa.Column("roll", JSONB, nullable=True))


def downgrade() -> None:
    # Only how lines are drawn is lost: every line's text, speaker and tone stay.
    op.drop_column("story_blocks", "roll")
    op.drop_column("story_blocks", "speaker_ref")
