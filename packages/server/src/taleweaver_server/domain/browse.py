"""The data browser's allow-list: which tables an admin may read, which columns they show
(never a hash or an embedding), how they are scoped by game, and how cells are shown."""

import json
from dataclasses import dataclass
from typing import Any

CELL_LIMIT = 300


@dataclass(frozen=True)
class BrowseTable:
    name: str
    columns: tuple[str, ...]
    scope: str | None  # the column holding the game's id, or None (not per game)
    order: tuple[str, ...]  # newest first by these, ending in the key (stable pages)


@dataclass(frozen=True)
class BrowsePage:
    columns: tuple[str, ...]
    rows: list[list[str]]
    more: bool


ALLOWED: tuple[BrowseTable, ...] = (
    BrowseTable(
        "users",
        (
            "id",
            "username",
            "role",
            "disabled",
            "created_at",
            "daily_limit_usd",
            "monthly_limit_usd",
        ),
        None,
        ("created_at", "id"),
    ),
    BrowseTable(
        "games",
        (
            "id",
            "owner_id",
            "title",
            "premise",
            "status",
            "currency",
            "options",
            "created_at",
            "last_played_at",
        ),
        "id",
        ("last_played_at", "id"),
    ),
    BrowseTable(
        "game_state",
        (
            "game_id",
            "day",
            "hour",
            "location_id",
            "turn",
            "coins",
            "pending_fight",
            "haggles",
            "memory_next",
            "memory_failures",
            "recap",
            "recap_turn",
            "recap_shown_turn",
        ),
        "game_id",
        ("turn", "game_id"),
    ),
    BrowseTable(
        "party_members",
        ("game_id", "character_id", "position", "is_hero", "sheet"),
        "game_id",
        ("position", "game_id", "character_id"),
    ),
    BrowseTable("inventory", ("game_id", "item_id", "count"), "game_id", ("item_id", "game_id")),
    BrowseTable(
        "entities",
        (
            "game_id",
            "id",
            "kind",
            "name",
            "summary",
            "secret",
            "status",
            "attitude",
            "place_id",
            "sheet",
            "shop",
            "created_turn",
            "updated_turn",
        ),
        "game_id",
        ("updated_turn", "game_id", "id"),
    ),
    BrowseTable(
        "facts",
        ("id", "game_id", "subject_id", "text", "secret", "created_turn", "superseded_by"),
        "game_id",
        ("created_turn", "id"),
    ),
    BrowseTable(
        "memory_docs",
        (
            "id",
            "game_id",
            "kind",
            "fact_id",
            "text",
            "secret",
            "turn_from",
            "turn_to",
            "created_at",
        ),
        "game_id",
        ("created_at", "id"),
    ),
    BrowseTable(
        "turns",
        (
            "game_id",
            "number",
            "kind",
            "player_input",
            "plans",
            "results",
            "narration",
            "created_at",
        ),
        "game_id",
        ("number", "game_id"),
    ),
    BrowseTable(
        "story_blocks",
        ("game_id", "seq", "turn", "kind", "speaker", "text", "tone", "created_at"),
        "game_id",
        ("seq", "game_id"),
    ),
    BrowseTable(
        "notes", ("game_id", "number", "text", "created_at"), "game_id", ("number", "game_id")
    ),
    BrowseTable(
        "usage",
        (
            "id",
            "user_id",
            "game_id",
            "role",
            "provider",
            "model",
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "cost_usd",
            "created_at",
        ),
        "game_id",
        ("created_at", "id"),
    ),
    BrowseTable(
        "jobs",
        (
            "id",
            "kind",
            "game_id",
            "key",
            "payload",
            "status",
            "attempts",
            "run_after",
            "last_error",
            "created_at",
            "updated_at",
        ),
        "game_id",
        ("created_at", "id"),
    ),
    BrowseTable(
        "invites",
        ("id", "role", "created_by", "created_at", "expires_at", "used_by", "used_at"),
        None,
        ("created_at", "id"),
    ),
    BrowseTable(
        "audit_log", ("id", "at", "admin_id", "action", "target", "detail"), None, ("at", "id")
    ),
)


def table_named(name: str) -> BrowseTable | None:
    return next((t for t in ALLOWED if t.name == name), None)


def cell(value: Any) -> str:
    """A cell as text: JSON compact, None empty, cut at CELL_LIMIT characters."""
    if value is None:
        text = ""
    elif isinstance(value, dict | list):
        text = json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)
    else:
        text = str(getattr(value, "value", value))
    return text if len(text) <= CELL_LIMIT else text[: CELL_LIMIT - 1] + "…"
