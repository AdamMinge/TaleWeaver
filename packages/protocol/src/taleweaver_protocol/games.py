"""A player's games: creating and listing them."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from ._base import WireModel


class GameOptionsInfo(WireModel):
    narration_language: str = "English"
    suggestions: bool = True
    rolls: Literal["few", "normal", "many"] = "normal"
    permadeath: bool = False


class NewGameRequest(WireModel):
    pack_id: str
    archetype_id: str
    hero_name: str
    title: str
    premise: str = ""
    options: GameOptionsInfo = GameOptionsInfo()


class GameSummary(WireModel):
    id: UUID
    title: str
    pack_id: str
    hero_name: str
    hero_level: int
    last_played_at: datetime
    status: Literal["active", "ended", "archived"]


class CreatedResponse(WireModel):
    id: UUID
