"""Luck: a game's points to spend on a roll or a twist of fate, and whether the next roll
spends one. Games already going start with full luck.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "game_state", sa.Column("luck", sa.Integer, nullable=False, server_default=sa.text("3"))
    )
    op.add_column(
        "game_state",
        sa.Column("lucky", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    # Luck is lost, nothing else: a game upgraded again starts with full luck.
    op.drop_column("game_state", "lucky")
    op.drop_column("game_state", "luck")
