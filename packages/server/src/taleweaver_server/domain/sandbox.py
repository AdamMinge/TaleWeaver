"""Test mode's scenarios: a prepared situation (a fight, a shop, level-up, gear, camp)
an admin plays by hand on the real rules, with no game master. Read from YAML by an
adapter; strict, so a typo in a file is an error, not a silent default."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator
from taleweaver_engine.content import Slot
from taleweaver_engine.economy.haggle import Attitude

OpensKind = Literal["fight", "shop", "gear", "levelup", "camp"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Member(_Strict):
    archetype: str
    name: str
    level: int = 1
    attribute_points: int = 0
    skill_points: int = 0
    ability_picks: int = 0
    hp: int | None = None  # None: full
    equipment: dict[Slot, str] | None = None  # None: the class's own


class Companion(Member):
    id: str


class Merchant(_Strict):
    id: str
    name: str
    attitude: Attitude = Attitude.NEUTRAL
    stock: dict[str, int]


class Foe(_Strict):
    creature: str
    name: str = ""
    boss: bool = False


class FightOpens(_Strict):
    foes: list[Foe]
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
    inventory: dict[str, int] = {}  # the whole bag, exactly
    coins: int = 0  # exactly
    merchant: Merchant | None = None
    opens: Opens
