"""The world the GM keeps: people, places, factions, leads and quests."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.economy.haggle import Attitude

ENTITY_ID: Final = r"^[a-z0-9][a-z0-9-]{0,39}$"  # chosen by the GM: lowercase, hyphens


class EntityKind(StrEnum):
    PERSON = "person"
    PLACE = "place"
    FACTION = "faction"
    THREAD = "thread"  # a lead the party may follow
    QUEST = "quest"


class EntityStatus(StrEnum):
    ACTIVE = "active"
    RESOLVED = "resolved"
    FAILED = "failed"
    GONE = "gone"


class Entity(BaseModel):
    """Someone or something the story keeps track of. A secret one appears only in the GM's
    context until it is revealed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    game_id: UUID
    id: str
    kind: EntityKind
    name: str
    summary: str
    secret: bool = False
    status: EntityStatus = EntityStatus.ACTIVE
    attitude: Attitude | None = None  # people: how they feel about the party
    place_id: str | None = None  # where a person or faction is
    sheet: CharacterSheet | None = None  # people who can be rolled against or recruited
    shop: dict[str, int] | None = None  # a merchant's wares: item id -> count left (0: sold out)
    created_turn: int
    updated_turn: int


def names_a_secret(text: str, entities: Iterable[Entity]) -> bool:
    """A summary that names a secret entity is kept secret, whatever the keeper was told."""
    lowered = text.lower()
    return any(e.secret and (e.name.lower() in lowered or e.id in lowered) for e in entities)
