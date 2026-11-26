"""The world the GM keeps: people, places, factions, leads and quests."""

from enum import StrEnum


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
