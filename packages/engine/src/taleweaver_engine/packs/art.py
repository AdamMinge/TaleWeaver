"""A pack's art style: how pictures of its people, creatures, places and items should look.

`framing` says how each kind of subject is shown; `{subject}` is where its words go. A kind
the pack leaves out uses DEFAULT_FRAMING.
"""

from collections.abc import Mapping
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

FramingKind = Literal["person", "creature", "place", "faction", "item", "archetype"]

SUBJECT: Final = "{subject}"

DEFAULT_FRAMING: Final[Mapping[FramingKind, str]] = {
    "person": "head-and-shoulders portrait of {subject}, looking at the viewer",
    "creature": "full-body view of {subject}, in its natural surroundings",
    "place": "wide establishing view of {subject}",
    "faction": "heraldic banner or emblem of {subject}",
    "item": "{subject}, alone, centered on a plain parchment background",
    "archetype": "full-body portrait of a {subject}, in their working clothes and gear",
}


class ArtStyle(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    style: str = Field(min_length=1, max_length=400)
    avoid: str = Field(default="", max_length=400)
    framing: Mapping[FramingKind, str] = {}

    @field_validator("framing")
    @classmethod
    def _has_subject(cls, value: Mapping[FramingKind, str]) -> Mapping[FramingKind, str]:
        for kind, text in value.items():
            if SUBJECT not in text:
                raise ValueError(f"the {kind} framing must contain {SUBJECT}")
        return value

    def framing_for(self, kind: FramingKind) -> str:
        return self.framing.get(kind) or DEFAULT_FRAMING[kind]


DEFAULT_ART: Final = ArtStyle(
    style="painted fantasy illustration, rich colour, soft light, detailed",
    avoid="text, watermark, signature, photograph, nudity, gore, blurry, deformed",
)
