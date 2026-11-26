"""Core schema: users, packs and pack versions, games with their content, state, party
and inventory.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)


def _game_fk() -> sa.ForeignKey:
    return sa.ForeignKey("games.id", ondelete="CASCADE")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("username", sa.Text, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("password_hash", sa.Text, nullable=True),
        sa.Column("disabled", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", TS, nullable=False),
        sa.CheckConstraint("role in ('player', 'admin')", name="ck_users_role"),
    )
    op.create_index("uq_users_username_lower", "users", [sa.text("lower(username)")], unique=True)
    op.create_table(
        "packs",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("builtin", sa.Boolean, nullable=False),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_table(
        "pack_versions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("pack_id", sa.Text, sa.ForeignKey("packs.id"), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("manifest_version", sa.Integer, nullable=False),
        sa.Column("checksum", sa.Text, nullable=False),
        sa.Column("files", JSONB, nullable=False),
        sa.Column("published", sa.Boolean, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("pack_id", "revision", name="uq_pack_versions_revision"),
        sa.UniqueConstraint("pack_id", "checksum", name="uq_pack_versions_checksum"),
    )
    op.create_table(
        "games",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_id", UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("premise", sa.Text, nullable=False),
        sa.Column(
            "pack_version_id", UUID(as_uuid=True), sa.ForeignKey("pack_versions.id"), nullable=False
        ),
        sa.Column("chain", JSONB, nullable=False),
        sa.Column("setting", sa.Text, nullable=False),
        sa.Column("currency", sa.Text, nullable=False),
        sa.Column("rewards", JSONB, nullable=False),
        sa.Column("options", JSONB, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("last_played_at", TS, nullable=False),
        sa.CheckConstraint("status in ('active', 'ended', 'archived')", name="ck_games_status"),
    )
    op.create_index("ix_games_owner_id", "games", ["owner_id"])
    op.create_table(
        "game_content",
        sa.Column("game_id", UUID(as_uuid=True), _game_fk(), nullable=False),
        sa.Column("seq", sa.BigInteger, sa.Identity(), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("entry_id", sa.Text, nullable=False),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("generated", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.PrimaryKeyConstraint("game_id", "kind", "entry_id", name="pk_game_content"),
    )
    op.create_table(
        "game_state",
        sa.Column("game_id", UUID(as_uuid=True), _game_fk(), primary_key=True),
        sa.Column("dice", JSONB, nullable=False),
        sa.Column("day", sa.Integer, nullable=False),
        sa.Column("hour", sa.Integer, nullable=False),
        sa.Column("location_id", sa.Text, nullable=True),
        sa.Column("turn", sa.Integer, nullable=False),
        sa.Column("coins", sa.Integer, nullable=False),
        sa.Column("pending_fight", JSONB, nullable=True),
        sa.Column("haggles", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.CheckConstraint("hour between 0 and 23", name="ck_game_state_hour"),
        sa.CheckConstraint("day >= 1", name="ck_game_state_day"),
        sa.CheckConstraint("coins >= 0", name="ck_game_state_coins"),
    )
    op.create_table(
        "party_members",
        sa.Column("game_id", UUID(as_uuid=True), _game_fk(), nullable=False),
        sa.Column("character_id", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("is_hero", sa.Boolean, nullable=False),
        sa.Column("sheet", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("game_id", "character_id", name="pk_party_members"),
    )
    op.create_table(
        "inventory",
        sa.Column("game_id", UUID(as_uuid=True), _game_fk(), nullable=False),
        sa.Column("item_id", sa.Text, nullable=False),
        sa.Column("count", sa.Integer, nullable=False),
        sa.PrimaryKeyConstraint("game_id", "item_id", name="pk_inventory"),
        sa.CheckConstraint("count > 0", name="ck_inventory_count"),
    )


def downgrade() -> None:
    for table in (
        "inventory",
        "party_members",
        "game_state",
        "game_content",
        "games",
        "pack_versions",
        "packs",
        "users",
    ):
        op.drop_table(table)
