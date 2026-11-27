"""Shops: a merchant's wares, on their entity.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("entities", sa.Column("shop", JSONB, nullable=True))


def downgrade() -> None:
    """Refuses while any merchant has a shop: downgrades never drop data casually.

    An entity without one holds the JSON value null (how the repository writes None), so
    only an object counts.
    """
    conn = op.get_bind()
    query = "SELECT EXISTS (SELECT 1 FROM entities WHERE jsonb_typeof(shop) = 'object')"
    if conn.execute(sa.text(query)).scalar():
        raise RuntimeError("entities.shop holds data: export or delete it before downgrading")
    op.drop_column("entities", "shop")
