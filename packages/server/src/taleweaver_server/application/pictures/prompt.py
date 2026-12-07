"""Prompts from a pack's art style and a subject's own words: pure and stable.

No language model writes prompts: the same subject and style always ask for the same
picture, and asking costs nothing.
"""

import hashlib
from collections.abc import Mapping, Sequence
from typing import Final

from taleweaver_engine.packs.art import SUBJECT, ArtStyle, FramingKind

from taleweaver_server.domain.pictures import PictureKey, PictureRequest

MAX_SUBJECT_WORDS: Final = 60
PORTRAIT: Final = (832, 1216)
LANDSCAPE: Final = (1216, 832)
SQUARE: Final = (1024, 1024)
SIZES: Final[Mapping[FramingKind, tuple[int, int]]] = {
    "person": PORTRAIT,
    "creature": PORTRAIT,
    "archetype": PORTRAIT,
    "place": LANDSCAPE,
    "item": SQUARE,
    "faction": SQUARE,
}


def subject_text(name: str, details: Sequence[str]) -> str:
    """The name, then the details that say something, cut to MAX_SUBJECT_WORDS words."""
    text = ", ".join([name, *(d.strip() for d in details if d.strip())])
    words = text.split()
    if len(words) <= MAX_SUBJECT_WORDS:
        return " ".join(words)
    return " ".join(words[:MAX_SUBJECT_WORDS]).rstrip(",;.")


def seed_for(key_text: str, remakes: int) -> int:
    first = int.from_bytes(hashlib.sha256(key_text.encode()).digest()[:4], "big")
    return (first + remakes) % 2**32


def style_hash(art: ArtStyle, framing: FramingKind) -> str:
    """What a picture of this kind was made with: changes only when its look would."""
    text = "\n".join([art.style, art.avoid, art.framing_for(framing)])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def build_request(
    art: ArtStyle, framing: FramingKind, key: PictureKey, subject: str, *, remakes: int
) -> PictureRequest:
    width, height = SIZES[framing]
    return PictureRequest(
        prompt=f"{art.framing_for(framing).replace(SUBJECT, subject)}, {art.style}",
        negative=art.avoid,
        width=width,
        height=height,
        seed=seed_for(key.text, remakes),
        style_hash=style_hash(art, framing),
    )
