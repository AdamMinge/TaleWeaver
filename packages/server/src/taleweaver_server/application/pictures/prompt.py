"""Prompts from a pack's art style and a subject's own words: pure and stable.

No language model writes prompts: the same subject and style always ask for the same
picture, and asking costs nothing.
"""

import hashlib
import re
from collections.abc import Mapping, Sequence
from typing import Final

from taleweaver_engine.packs.art import SUBJECT, ArtStyle, FramingKind

from taleweaver_server.domain.pictures import PictureKey, PictureRequest

MAX_SUBJECT_WORDS: Final = 60
SAFETY_AVOID: Final = "nudity, nsfw, sexual content, explicit gore"  # every picture, any pack
_UNSAFE: Final = re.compile(  # words that never belong in a picture's subject
    r"\b(?:nude|nudes|nudity|naked|nsfw|sex|sexual|sexy|erotic|porn\w*|hentai|genital\w*|"
    r"penis|vagina|breasts?|nipples?|topless|lingerie|fetish\w*|orgy|rape\w*|"
    r"gore|gory|disembowel\w*|dismember\w*|decapitat\w*|mutilat\w*)\b",
    re.IGNORECASE,
)
_TRAILING: Final = ".,;:!? "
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
    kept = (d.strip().rstrip(_TRAILING) for d in details)
    text = ", ".join([name.strip().rstrip(_TRAILING), *(d for d in kept if d)])
    words = text.split()
    if len(words) <= MAX_SUBJECT_WORDS:
        return " ".join(words)
    return " ".join(words[:MAX_SUBJECT_WORDS]).rstrip(",;.")


def unsafe(subject: str) -> bool:
    """Whether a subject asks for what no picture here shows. A game's people and places
    are named by its GM, and its heroes by players: either can be steered."""
    return _UNSAFE.search(subject) is not None


def avoiding(art: ArtStyle) -> str:
    """The pack's own avoid list, then the server's, each term once."""
    terms: dict[str, str] = {}
    for term in f"{art.avoid},{SAFETY_AVOID}".split(","):
        if term.strip():
            terms.setdefault(term.strip().casefold(), term.strip())
    return ", ".join(terms.values())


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
        negative=avoiding(art),
        width=width,
        height=height,
        seed=seed_for(key.text, remakes),
        style_hash=style_hash(art, framing),
    )
