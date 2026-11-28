import asyncio
import sys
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
    "entities",
    "turns",
    "facts",
    "memory_docs",
    "jobs",
    "notes",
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


def _alembic(url: str, action: str, target: str) -> None:
    from alembic import command
    from alembic.config import Config
    from taleweaver_server.adapters.db.migrate import MIGRATIONS

    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.attributes["database_url"] = url
    getattr(command, action)(config, target)


async def test_world_downgrade_refuses_while_holding_data(pg_url: str) -> None:
    admin = create_db_engine(pg_url).execution_options(isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text("drop database if exists downgrade_check with (force)"))
        await conn.execute(text("create database downgrade_check"))
    url = pg_url.rsplit("/", 1)[0] + "/downgrade_check"
    await asyncio.to_thread(migrate, url)
    engine = create_db_engine(url)
    async with engine.begin() as conn:
        for statement in SEED_GAME.strip().split(";\n"):
            await conn.execute(text(statement))
        await conn.execute(
            text(
                "insert into turns (game_id, number, kind, player_input, plans, results,"
                " narration, created_at) values ('00000000-0000-0000-0000-000000000003', 0,"
                " 'opening', '', '[]', '[]', 'told', now())"
            )
        )
    with pytest.raises(RuntimeError, match="turns holds data"):
        await asyncio.to_thread(_alembic, url, "downgrade", "0005")
    async with engine.begin() as conn:
        await conn.execute(text("delete from turns"))
    await asyncio.to_thread(_alembic, url, "downgrade", "0005")  # empty: allowed
    await engine.dispose()
    async with admin.connect() as conn:
        await conn.execute(text("drop database downgrade_check with (force)"))
    await admin.dispose()


ENTITY = (
    "insert into entities (game_id, id, kind, name, summary, secret, status, shop,"
    " created_turn, updated_turn) values ('00000000-0000-0000-0000-000000000003',"
    " '{id}', '{kind}', 'X', '-', false, 'active', '{shop}'::jsonb, 0, 0)"
)


async def test_shops_downgrade_refuses_only_with_wares(pg_url: str) -> None:
    admin = create_db_engine(pg_url).execution_options(isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text("drop database if exists shops_check with (force)"))
        await conn.execute(text("create database shops_check"))
    url = pg_url.rsplit("/", 1)[0] + "/shops_check"
    await asyncio.to_thread(migrate, url)
    engine = create_db_engine(url)
    async with engine.begin() as conn:
        for statement in SEED_GAME.strip().split(";\n"):
            await conn.execute(text(statement))
        # The repository writes shop=None as the JSON value null, not SQL NULL.
        await conn.execute(text(ENTITY.format(id="wendt", kind="place", shop="null")))
    await asyncio.to_thread(_alembic, url, "downgrade", "0008")  # no merchant: allowed
    await asyncio.to_thread(migrate, url)
    async with engine.begin() as conn:
        await conn.execute(text(ENTITY.format(id="oda", kind="person", shop='{"potion": 3}')))
    with pytest.raises(RuntimeError, match=r"entities\.shop holds data"):
        await asyncio.to_thread(_alembic, url, "downgrade", "0008")
    await engine.dispose()
    async with admin.connect() as conn:
        await conn.execute(text("drop database shops_check with (force)"))
    await admin.dispose()


async def test_settings_downgrade_refuses_while_holding_data(pg_url: str) -> None:
    admin = create_db_engine(pg_url).execution_options(isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text("drop database if exists settings_check with (force)"))
        await conn.execute(text("create database settings_check"))
    url = pg_url.rsplit("/", 1)[0] + "/settings_check"
    await asyncio.to_thread(migrate, url)
    engine = create_db_engine(url)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "insert into server_settings (key, value, updated_at)"
                " values ('default_pack', '\"base\"'::jsonb, now())"
            )
        )
    with pytest.raises(RuntimeError, match="server_settings holds data"):
        await asyncio.to_thread(_alembic, url, "downgrade", "0010")
    async with engine.begin() as conn:
        await conn.execute(text("delete from server_settings"))
    await asyncio.to_thread(_alembic, url, "downgrade", "0010")  # empty: allowed
    await engine.dispose()
    async with admin.connect() as conn:
        await conn.execute(text("drop database settings_check with (force)"))
    await admin.dispose()


async def test_two_concurrent_migrations_both_succeed(pg_url: str) -> None:
    admin = create_db_engine(pg_url).execution_options(isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text("drop database if exists migrate_race with (force)"))
        await conn.execute(text("create database migrate_race"))
    url = pg_url.rsplit("/", 1)[0] + "/migrate_race"
    # Separate processes, like the API and the worker (Alembic's context is process-global).
    script = "import sys; from taleweaver_server.adapters.db.migrate import migrate; migrate(sys.argv[1])"
    runs = [
        await asyncio.create_subprocess_exec(
            sys.executable, "-c", script, url, stderr=asyncio.subprocess.PIPE
        )
        for _ in range(2)
    ]
    results = await asyncio.wait_for(asyncio.gather(*(r.communicate() for r in runs)), 120)
    assert [r.returncode for r in runs] == [0, 0], [err.decode()[-500:] for _, err in results]
    async with admin.connect() as conn:
        await conn.execute(text("drop database migrate_race with (force)"))
    await admin.dispose()


async def test_vector_search_has_no_approximate_index(migrated_url: str) -> None:
    """An HNSW scan filters by game after its candidates, so a game's vector hits can
    vanish; per-game doc counts are small enough for an exact scan."""
    engine = create_db_engine(migrated_url)
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("select indexdef from pg_indexes where tablename = 'memory_docs'")
        )
        definitions = [r[0] for r in rows]
    await engine.dispose()
    assert definitions and not any("hnsw" in d.lower() for d in definitions)
