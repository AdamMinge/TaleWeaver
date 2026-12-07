"""Pictures: what one shows (its key), how it was asked for, and how it is kept.

A key names its subject, never a request: one key, one picture, until an admin remakes it.
Pack pictures (`pack/<pack>/<kind>/<id>`) are shared by every game of that pack; game
pictures (`game/<game>/<kind>/<id>`) belong to that game.
"""

import re
from datetime import datetime
from typing import Final, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict

PictureKind = Literal["creature", "item", "archetype", "member", "entity"]
Scope = Literal["pack", "game"]

PACK_KINDS: Final[frozenset[str]] = frozenset({"creature", "item", "archetype"})
GAME_KINDS: Final[frozenset[str]] = frozenset({"creature", "item", "member", "entity"})
SUBJECT_ID: Final = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_UUID: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PictureKey(_Model):
    scope: Scope
    owner: str  # the pack id, or the game id as text
    kind: PictureKind
    subject: str

    @property
    def text(self) -> str:
        return f"{self.scope}/{self.owner}/{self.kind}/{self.subject}"

    @property
    def game_id(self) -> UUID | None:
        return UUID(self.owner) if self.scope == "game" else None

    @property
    def pack_id(self) -> str | None:
        return self.owner if self.scope == "pack" else None

    @classmethod
    def parse(cls, text: str) -> Self:
        """The key `text` names; ValueError when it isn't a well-formed key."""
        parts = text.split("/")
        if len(parts) != 4:  # noqa: PLR2004 - scope, owner, kind, subject
            raise ValueError("not a picture key")
        scope, owner, kind, subject = parts
        return cls.of(scope, owner, kind, subject)

    @classmethod
    def of(cls, scope: str, owner: str, kind: str, subject: str) -> Self:
        """A checked key from its parts; ValueError on any part that doesn't fit."""
        if scope == "pack":
            ok = kind in PACK_KINDS and SUBJECT_ID.match(owner) is not None
        elif scope == "game":
            ok = kind in GAME_KINDS and _UUID.match(owner) is not None
        else:
            ok = False
        if not ok or SUBJECT_ID.match(subject) is None:
            raise ValueError("not a picture key")
        return cls.model_validate(
            {"scope": scope, "owner": owner, "kind": kind, "subject": subject}
        )


class PictureRequest(_Model):
    """What the image generator is asked for."""

    prompt: str
    negative: str
    width: int
    height: int
    seed: int
    style_hash: str


class Picture(_Model):
    """A made picture's record (its bytes are kept beside it)."""

    key: str
    pack_id: str | None
    game_id: UUID | None
    kind: PictureKind
    subject_id: str
    prompt: str
    negative: str
    style_hash: str
    seed: int
    remakes: int
    checkpoint: str
    width: int
    height: int
    created_at: datetime


PictureData = tuple[Picture, bytes]


def check_one_owner(picture: Picture) -> None:
    """A picture belongs to a pack or to a game, never both or neither."""
    if (picture.pack_id is None) == (picture.game_id is None):
        raise ValueError("a picture needs exactly one owner: a pack or a game")
