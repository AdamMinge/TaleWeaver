"""Postgres helpers for server tests."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from taleweaver_server.adapters.db.engine import create_db_engine

CORE_TABLES = (
    "users, packs, pack_versions, games, game_content, game_state, party_members, inventory,"
    " auth_tokens, invites, usage, story_blocks, entities, turns, facts, memory_docs, jobs, notes"
)


async def clean_engine(url: str) -> AsyncEngine:
    """An engine on a database emptied of all game data."""
    engine = create_db_engine(url)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {CORE_TABLES} CASCADE"))
    return engine
