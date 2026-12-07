"""Where a view's pictures are, as paths under the API root ("" when nothing can be).

Views always carry them: the client asks only when the server says it makes pictures.
Inside a game the game's path is used even for pack content; the server sends the pack's
picture when the thing came from the pack.
"""

from typing import Literal
from uuid import UUID

from taleweaver_engine.character import CharacterSheet

from taleweaver_server.domain.pictures import SUBJECT_ID, PictureKind


def game_picture(game_id: UUID, kind: PictureKind, subject: str) -> str:
    if not subject or SUBJECT_ID.match(subject) is None:
        return ""
    return f"games/{game_id}/pictures/{kind}/{subject}"


def pack_picture(pack_id: str, kind: PictureKind, subject: str) -> str:
    if SUBJECT_ID.match(pack_id) is None or SUBJECT_ID.match(subject) is None:
        return ""
    return f"packs/{pack_id}/pictures/{kind}/{subject}"


def combatant_picture(game_id: UUID, sheet: CharacterSheet, side: Literal["party", "enemy"]) -> str:
    """A member, a creature (each wolf of a pack shares one), or a GM person who fights."""
    if side == "party":
        return game_picture(game_id, "member", sheet.id)
    if sheet.creature_id:
        return game_picture(game_id, "creature", sheet.creature_id)
    return game_picture(game_id, "entity", sheet.id)
