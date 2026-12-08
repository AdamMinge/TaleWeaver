"""Admin-panel sign-ins get their own token scope (shorter-lived, never usable in play).

Existing tokens become play tokens, so admins sign in to the panel once more.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "auth_tokens",
        sa.Column("scope", sa.Text, nullable=False, server_default=sa.text("'play'")),
    )


def downgrade() -> None:
    op.execute("DELETE FROM auth_tokens WHERE scope = 'admin'")  # sign-ins, not data
    op.drop_column("auth_tokens", "scope")
