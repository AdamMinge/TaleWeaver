"""What the GM decides each turn (a `TurnPlan` of typed operations) and what came of it.

Reply models are strict (§8.4): every field is required, optional ones are nullable, and
no field carries numeric limits. Resolve checks ranges, so a bad number is a repairable
error, not a failed call. The model never names amounts: it picks a `RewardTier`.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from taleweaver_engine.checks import DCTier, Outcome
from taleweaver_engine.economy.haggle import Attitude
from taleweaver_engine.economy.rewards import RewardTier
from taleweaver_engine.stats import Attribute

from .world import EntityKind, EntityStatus


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


DC = Literal["easy", "moderate", "hard", "very_hard", "heroic"]
DC_TIERS: dict[str, DCTier] = {
    "easy": DCTier.EASY,
    "moderate": DCTier.MODERATE,
    "hard": DCTier.HARD,
    "very_hard": DCTier.VERY_HARD,
    "heroic": DCTier.HEROIC,
}


class Gate(_Strict):
    """Apply an operation only when an earlier check in the plan ended one of these ways."""

    check: str  # the label of an earlier Check or OpposedCheck
    outcomes: list[Outcome]


class _Op(_Strict):
    when: Gate | None


class Check(_Op):
    op: Literal["check"]
    label: str
    who: str  # a party member id
    attribute: Attribute
    skill: str | None
    dc: DC
    reason: str


class OpposedCheck(_Op):
    op: Literal["opposed_check"]
    label: str
    who: str
    attribute: Attribute
    skill: str | None
    against: str  # an entity id (a person with a sheet)
    their_attribute: Attribute
    their_skill: str | None
    reason: str


class GiveItem(_Op):
    op: Literal["give_item"]
    item: str
    count: int


class TakeItem(_Op):
    op: Literal["take_item"]
    item: str
    count: int


class GiveCoin(_Op):
    op: Literal["give_coin"]
    size: RewardTier
    reason: str


class TakeCoin(_Op):
    """Fees, fines and bribes."""

    op: Literal["take_coin"]
    size: RewardTier
    reason: str


class AwardXp(_Op):
    op: Literal["award_xp"]
    size: RewardTier
    reason: str


class GiveRewardItem(_Op):
    op: Literal["give_reward_item"]
    size: RewardTier


class CreateEntity(_Op):
    op: Literal["create_entity"]
    id: str
    kind: EntityKind
    name: str
    summary: str
    secret: bool
    attitude: Attitude | None  # people only
    place: str | None  # where it is: a place entity id
    template: str | None  # people only: an archetype or creature id gives them a sheet


class UpdateEntity(_Op):
    op: Literal["update_entity"]
    id: str
    summary: str | None
    status: EntityStatus | None
    place: str | None


class ChangeAttitude(_Op):
    op: Literal["change_attitude"]
    id: str
    attitude: Attitude


class Reveal(_Op):
    op: Literal["reveal"]
    id: str


class MoveParty(_Op):
    op: Literal["move_party"]
    place: str


class PassTime(_Op):
    op: Literal["pass_time"]
    hours: int


class Rest(_Op):
    op: Literal["rest"]
    hours: int


class AddCompanion(_Op):
    op: Literal["add_companion"]
    id: str


class RemoveCompanion(_Op):
    op: Literal["remove_companion"]
    id: str


class TeachAbility(_Op):
    op: Literal["teach_ability"]
    who: str
    ability: str


Operation = Annotated[
    Check
    | OpposedCheck
    | GiveItem
    | TakeItem
    | GiveCoin
    | TakeCoin
    | AwardXp
    | GiveRewardItem
    | CreateEntity
    | UpdateEntity
    | ChangeAttitude
    | Reveal
    | MoveParty
    | PassTime
    | Rest
    | AddCompanion
    | RemoveCompanion
    | TeachAbility,
    Field(discriminator="op"),
]


class TurnPlan(_Strict):
    interpretation: str  # what the player is trying to do
    operations: list[Operation]
    narration_notes: str  # for the narrator: tone, what to emphasise
    follow_up: bool  # plan once more after these results are known


class OpResult(_Strict):
    """What one operation came to (not a reply schema, so defaults are fine)."""

    round: int
    index: int
    op: str
    status: Literal["applied", "skipped", "dropped"]
    summary: str  # written for the narrator
    outcome: Outcome | None = None
    error: str | None = None


class TurnRecord(BaseModel):
    """One played turn, as stored: what was asked, planned, settled and told."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    game_id: UUID
    number: int  # 0 is the opening
    kind: Literal["opening", "action"]
    player_input: str
    plans: tuple[TurnPlan, ...]
    results: tuple[OpResult, ...]
    narration: str  # the latest telling (/retry replaces it)
    created_at: datetime
