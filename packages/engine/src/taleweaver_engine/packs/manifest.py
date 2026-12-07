"""A pack's manifest (`pack.yml`)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..economy.rewards import RewardTables
from .art import ArtStyle


class PackManifest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1]
    id: str = Field(pattern=r"^[a-z0-9_-]+$")
    name: str
    version: int = Field(ge=1)
    description: str = ""
    extends: list[str] = []
    remove: dict[str, list[str]] = {}  # content kind -> ids dropped from what is inherited
    currency: str | None = None  # the coin's name; the last pack in a chain that sets it wins
    rewards: RewardTables | None = (
        None  # reward tiers; the last pack in a chain that sets them wins
    )
    art: ArtStyle | None = None  # how its pictures look; the last pack in a chain that sets it wins
