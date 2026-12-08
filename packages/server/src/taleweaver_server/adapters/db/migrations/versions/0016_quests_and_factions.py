"""Quest steps, and the faction a person belongs to.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("entities", sa.Column("faction_id", sa.Text, nullable=True))
    op.add_column(
        "entities",
        sa.Column("steps", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
    )


def downgrade() -> None:
    # Steps and memberships are lost, nothing else: the quests and people stay.
    op.drop_column("entities", "steps")
    op.drop_column("entities", "faction_id")
