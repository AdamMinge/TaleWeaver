"""Effect blocks: the composable units abilities, items and statuses are built from.

A new effect type is one subclass declared with `key=...` (plus its cost rule in
`budget` and, later, its combat resolver); nothing else needs to change.
"""

from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializeAsAny,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
)

from .stats import MODIFIER_KEYS, Attribute

ALL_NEGATIVE = "all_negative"  # remove_status target: every negative status

EFFECT_TYPES: dict[str, type["EffectBase"]] = {}


class EffectBase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    effect_key: ClassVar[str]
    on: Literal["target", "self"] = "target"

    def __init_subclass__(cls, *, key: str | None = None, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if key is None:
            return
        if key in EFFECT_TYPES:
            raise TypeError(f"duplicate effect key {key!r}")
        cls.effect_key = key
        EFFECT_TYPES[key] = cls

    @model_serializer(mode="wrap")
    def _keyed(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        """Serialise as `{key: {fields}}`, the form `parse_effect` reads."""
        return {self.effect_key: handler(self)}


class DamageEffect(EffectBase, key="damage"):
    source: str
    power: int = Field(default=0, ge=0)
    scales_with: Attribute | None = None
    ignore_defense: bool = False
    power_per_stack: int = Field(default=0, ge=0)


class HealEffect(EffectBase, key="heal"):
    power: int = Field(ge=0)
    scales_with: Attribute | None = None


class ApplyStatusEffect(EffectBase, key="apply_status"):
    status: str
    chance: int = Field(default=100, ge=1, le=100)
    duration: int | None = Field(default=None, ge=1)


class RemoveStatusEffect(EffectBase, key="remove_status"):
    status: str  # ALL_NEGATIVE removes every negative status


class ModifyStatEffect(EffectBase, key="modify_stat"):
    stat: str
    amount: int
    duration: int = Field(default=3, ge=1)

    @field_validator("stat")
    @classmethod
    def _stat_known(cls, v: str) -> str:
        if v not in MODIFIER_KEYS:
            raise ValueError(f"unknown stat {v!r}")
        return v

    @field_validator("amount")
    @classmethod
    def _amount_nonzero(cls, v: int) -> int:
        if v == 0:
            raise ValueError("amount must be non-zero")
        return v


class ShieldEffect(EffectBase, key="shield"):
    amount: int = Field(ge=0)
    scales_with: Attribute | None = None
    duration: int = Field(default=3, ge=1)


class TimelineShiftEffect(EffectBase, key="timeline_shift"):
    amount: int  # delay units; positive pushes the target back


class RestoreResourceEffect(EffectBase, key="restore_resource"):
    resource: Literal["mp"]
    amount: int = Field(ge=0)


class ReviveEffect(EffectBase, key="revive"):
    hp_pct: int = Field(ge=1, le=100)


class EscapeEffect(EffectBase, key="escape"):
    """Flee the fight; no fields."""


def parse_effect(v: Any) -> EffectBase:
    if isinstance(v, EffectBase):
        return v
    if not isinstance(v, dict) or len(v) != 1:
        raise ValueError(f"effect must be a single-key mapping, got {v!r}")
    ((key, params),) = v.items()
    cls = EFFECT_TYPES.get(key)
    if cls is None:
        raise ValueError(f"unknown effect key {key!r}")
    if params is None:
        params = {}
    elif isinstance(params, dict) and True in params:
        # YAML 1.1 reads a bare `on:` key as the boolean True.
        params = {("on" if k is True else k): val for k, val in params.items()}
    return cls.model_validate(params)


Effect = Annotated[EffectBase, BeforeValidator(parse_effect), SerializeAsAny()]
