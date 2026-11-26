import asyncio
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from db_helpers import clean_engine
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.adapters.db.migrate import migrate
from taleweaver_server.adapters.db.tables import metadata

pytestmark = pytest.mark.docker

CORE_TABLES = {
    "users",
    "packs",
    "pack_versions",
    "games",
    "game_content",
    "game_state",
    "party_members",
    "inventory",
    "auth_tokens",
    "invites",
    "usage",
    "story_blocks",
}


async def test_migration_creates_the_core_tables(pg_url: str) -> None:
    await asyncio.to_thread(migrate, pg_url)
    engine = create_db_engine(pg_url)
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("select table_name from information_schema.tables where table_schema='public'")
        )
        names = {r[0] for r in rows}
    await engine.dispose()
    assert names >= CORE_TABLES


async def test_metadata_matches_migrations(pg_url: str) -> None:
    await asyncio.to_thread(migrate, pg_url)
    engine = create_db_engine(pg_url)

    def diff(sync_conn: Any) -> list[Any]:
        return list(compare_metadata(MigrationContext.configure(sync_conn), metadata))

    async with engine.connect() as conn:
        differences = await conn.run_sync(diff)
    await engine.dispose()
    assert differences == []


@pytest.mark.parametrize(
    "statement",
    [
        "insert into users (id, username, role, created_at) values (gen_random_uuid(), 'x', 'king', now())",
        "insert into users (id, username, role, created_at) values (gen_random_uuid(), 'Mira', 'player', now()),"
        " (gen_random_uuid(), 'mira', 'player', now())",
    ],
)
async def test_checks_reject_bad_rows(migrated_url: str, statement: str) -> None:
    engine = await clean_engine(migrated_url)
    async with engine.connect() as conn:
        with pytest.raises(IntegrityError):
            await conn.execute(text(statement))
        await conn.rollback()
    await engine.dispose()


SEED_GAME = """
insert into users (id, username, role, created_at)
  values ('00000000-0000-0000-0000-000000000001', 'owner', 'player', now());
insert into packs (id, name, description, builtin, created_at) values ('p', 'P', '', false, now());
insert into pack_versions (id, pack_id, revision, manifest_version, checksum, files, published, created_at)
  values ('00000000-0000-0000-0000-000000000002', 'p', 1, 1, 'c', '{}', true, now());
insert into games (id, owner_id, title, premise, pack_version_id, chain, setting, currency, rewards,
                   options, status, created_at, last_played_at)
  values ('00000000-0000-0000-0000-000000000003', '00000000-0000-0000-0000-000000000001', 't', '',
          '00000000-0000-0000-0000-000000000002', '[]', '', 'gold', '{}', '{}', 'active', now(), now());
"""
STATE = (
    "insert into game_state (game_id, dice, day, hour, turn, coins)"
    " values ('00000000-0000-0000-0000-000000000003', '{{}}', 1, {hour}, 0, {coins})"
)


@pytest.mark.parametrize(("hour", "coins"), [(24, 0), (8, -1)])
async def test_game_state_checks(migrated_url: str, hour: int, coins: int) -> None:
    engine = await clean_engine(migrated_url)
    async with engine.connect() as conn:
        for statement in filter(str.strip, SEED_GAME.split(";")):
            await conn.execute(text(statement))
        await conn.execute(text(STATE.format(hour=8, coins=0)))  # a valid row works
        await conn.execute(text("delete from game_state"))
        with pytest.raises(IntegrityError):
            await conn.execute(text(STATE.format(hour=hour, coins=coins)))
        await conn.rollback()
    await engine.dispose()
