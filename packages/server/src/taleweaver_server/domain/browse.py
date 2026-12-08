"""The data browser's allow-list: which tables an admin may read, which columns they show
(never a hash or an embedding), how they are scoped by game, how they are grouped and
first shown, and how cells are shown."""

import json
import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Final, Literal
from uuid import UUID

CELL_LIMIT = 300  # a cell in a table row
FULL_LIMIT = 20_000  # a cell shown whole (a card)
GROUPS: Final = ("Players", "Games", "System")

CellKind = Literal["empty", "bool", "number", "time", "id", "json", "text"]
_UUID: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


@dataclass(frozen=True)
class BrowseTable:
    name: str
    columns: tuple[str, ...]
    scope: str | None  # the column holding the game's id, or None (not per game)
    order: tuple[str, ...]  # newest first by these, ending in the key (stable pages)
    group: str = "System"  # one of GROUPS
    about: str = ""  # what its rows are, in a line
    cards: bool = False  # first shown as cards (wide rows, long text or JSON)


@dataclass(frozen=True)
class Cell:
    """One value as the browser shows it: its kind, a short text for a table row and the
    whole of it for a card (JSON indented)."""

    kind: CellKind
    text: str
    full: str


@dataclass(frozen=True)
class BrowsePage:
    columns: tuple[str, ...]
    rows: list[list[Cell]]
    more: bool


_TABLES: tuple[BrowseTable, ...] = (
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


# (group, what its rows are, first shown as cards)
_ABOUT: Final[dict[str, tuple[str, str, bool]]] = {
    "users": ("Players", "Accounts: role, limits, whether disabled.", False),
    "invites": ("Players", "Invite codes: who made them, who used them.", False),
    "games": ("Games", "Each game: owner, title, premise, options.", True),
    "game_state": ("Games", "Where each game stands: clock, place, coin, memory.", True),
    "party_members": ("Games", "Each game's party, with character sheets.", True),
    "inventory": ("Games", "The party's bag: item ids and counts.", False),
    "entities": ("Games", "People, places, factions, leads and quests the GM keeps.", True),
    "facts": ("Games", "What the memory keeper wrote down.", False),
    "memory_docs": ("Games", "Searchable memory: facts and scene summaries.", False),
    "turns": ("Games", "Each turn: what the player asked, the plans, results, narration.", True),
    "story_blocks": ("Games", "What the player reads, block by block.", False),
    "notes": ("Games", "The player's own notes.", False),
    "usage": ("System", "Every model call: tokens and cost.", False),
    "jobs": ("System", "Background work: memory, recaps, embeddings, pictures.", True),
    "audit_log": ("System", "What admins did, and when.", False),
}

ALLOWED: tuple[BrowseTable, ...] = tuple(
    replace(t, group=_ABOUT[t.name][0], about=_ABOUT[t.name][1], cards=_ABOUT[t.name][2])
    for t in _TABLES
)


def table_named(name: str) -> BrowseTable | None:
    return next((t for t in ALLOWED if t.name == name), None)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


_TIME: Final = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$"
)


def _kind_of(value: Any) -> tuple[CellKind, str, str]:  # noqa: PLR0911 - one branch a kind
    if value is None:
        return "empty", "", ""
    if isinstance(value, bool):
        return "bool", "yes" if value else "no", "yes" if value else "no"
    if isinstance(value, int | float | Decimal):
        return "number", str(value), str(value)
    if isinstance(value, datetime):
        return "time", value.strftime("%Y-%m-%d %H:%M"), value.isoformat()
    if isinstance(value, date):
        return "time", value.isoformat(), value.isoformat()
    if isinstance(value, UUID):
        return "id", str(value), str(value)
    if isinstance(value, dict | list | tuple):
        short = json.dumps(value, separators=(",", ":"), ensure_ascii=False, default=str)
        full = json.dumps(value, indent=2, ensure_ascii=False, default=str)
        return "json", short, full
    text = str(getattr(value, "value", value))
    if not text.strip():
        return "empty", "", ""
    if _UUID.match(text):
        return "id", text, text
    if _TIME.match(text):
        try:
            return _kind_of(datetime.fromisoformat(text))
        except ValueError:
            pass
    return "text", text, text


def cell(value: Any) -> Cell:
    """A value as the browser shows it: its kind, its row text cut at CELL_LIMIT
    characters, and its whole text cut at FULL_LIMIT."""
    kind, short, full = _kind_of(value)
    return Cell(kind, _cut(short, CELL_LIMIT), _cut(full, FULL_LIMIT))
