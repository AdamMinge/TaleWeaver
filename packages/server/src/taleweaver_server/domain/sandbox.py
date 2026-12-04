"""Test mode's scenarios: a prepared situation (a fight, a shop, level-up, gear, camp)
an admin plays by hand on the real rules, with no game master. Read from YAML by an
adapter; strict, so a typo in a file is an error, not a silent default."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from taleweaver_engine.content import Slot
from taleweaver_engine.economy.haggle import Attitude

OpensKind = Literal["fight", "shop", "gear", "levelup", "camp"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Count = Annotated[int, Field(ge=1)]  # an item count in a bag or a shop that has it
Points = Annotated[int, Field(ge=0)]


class Member(_Strict):
    archetype: str
    name: str
    level: int = Field(default=1, ge=1)
    attribute_points: Points = 0
    skill_points: Points = 0
    ability_picks: Points = 0
    hp: int | None = Field(default=None, ge=1)  # None: full; at most the maximum (checked
    # against the engine when the game is built)
    equipment: dict[Slot, str] | None = None  # None: the class's own


class Companion(Member):
    id: str


class Merchant(_Strict):
    id: str
    name: str
    attitude: Attitude = Attitude.NEUTRAL
    stock: dict[str, Points]  # 0: sold out


class Foe(_Strict):
    creature: str
    name: str = ""
    boss: bool = False


class FightOpens(_Strict):
    foes: list[Foe] = Field(min_length=1)
    can_flee: bool = True


class Opens(_Strict):
    """What the scenario opens: exactly one of these."""

    fight: FightOpens | None = None
    shop: str = ""  # a merchant id
    gear: str = ""  # a member: "hero" or a companion id
    levelup: str = ""
    camp: bool = False

    @model_validator(mode="after")
    def _exactly_one(self) -> Self:
        chosen = [self.fight is not None, bool(self.shop), bool(self.gear), bool(self.levelup)]
        if sum([*chosen, self.camp]) != 1:
            raise ValueError("a scenario opens exactly one of fight, shop, gear, levelup, camp")
        return self

    @property
    def kind(self) -> OpensKind:
        if self.fight is not None:
            return "fight"
        if self.shop:
            return "shop"
        if self.gear:
            return "gear"
        return "levelup" if self.levelup else "camp"

    @property
    def command(self) -> str:
        """What the client sends once connected ("" for a fight: the server shows it)."""
        return {
            "fight": "",
            "shop": f"/shop {self.shop}",
            "gear": f"/gear {self.gear}",
            "levelup": f"/levelup {self.levelup}",
            "camp": "/camp",
        }[self.kind]


class Scenario(_Strict):
    id: str
    title: str
    summary: str
    pack: str
    hero: Member
    companions: list[Companion] = []
    inventory: dict[str, Count] = {}  # the whole bag, exactly
    coins: Points = 0  # exactly
    merchant: Merchant | None = None
    opens: Opens

    @model_validator(mode="after")
    def _opens_something_here(self) -> Self:
        """A typo in a name is an error here, not a confusing screen in the client."""
        members = ["hero", *(c.id for c in self.companions)]
        merchant = [self.merchant.id] if self.merchant else []
        if len(set(members + merchant)) != len(members) + len(merchant):
            raise ValueError("companion and merchant ids must be different (and not 'hero')")
        shop, gear, levelup = self.opens.shop, self.opens.gear, self.opens.levelup
        if shop and shop not in merchant:
            raise ValueError(f"opens.shop names no merchant: {shop}")
        for kind, who in (("gear", gear), ("levelup", levelup)):
            if who and who not in members:
                raise ValueError(f"opens.{kind} names no party member: {who}")
        return self
