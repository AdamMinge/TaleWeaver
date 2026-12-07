"""A player's games: creating and listing them."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import StringConstraints

from ._base import WireModel

Language = Annotated[  # it goes into the GM's prompt: short, and no control characters
    str,
    StringConstraints(
        strip_whitespace=True, min_length=2, max_length=30, pattern=r"^[^\x00-\x1f\x7f]+$"
    ),
]


class GameOptionsInfo(WireModel):
    narration_language: Language = "English"  # it goes into the GM's prompt: kept short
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
    sandbox: bool = False  # a test-mode game (1.9); older servers never send it
    hero_picture: str = ""  # since 1.11: a path under the API root ("": none)


class ScenarioInfo(WireModel):
    """A test-mode scenario an admin can start (1.9)."""

    id: str
    title: str
    summary: str
    opens: Literal["fight", "shop", "gear", "levelup", "camp"]


class SandboxGame(WireModel):
    """A started scenario: its fresh test game, and the command to send once connected
    ("" for a fight, which the server shows on connect)."""

    game: GameSummary
    command: str


class CreatedResponse(WireModel):
    id: UUID
