"""The world the GM keeps: people, places, factions, leads and quests."""

import re
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.economy.haggle import Attitude

ENTITY_ID: Final = r"^[a-z0-9][a-z0-9-]{0,39}$"  # chosen by the GM: lowercase, hyphens


class EntityKind(StrEnum):
    PERSON = "person"
    PLACE = "place"
    FACTION = "faction"
    THREAD = "thread"  # a lead the party may follow
    QUEST = "quest"


class EntityStatus(StrEnum):
    ACTIVE = "active"
    RESOLVED = "resolved"
    FAILED = "failed"
    GONE = "gone"


MAX_STEPS: Final = 8  # a quest's steps, done ones included
MAX_STEP_CHARS: Final = 160


class QuestStep(BaseModel):
    """One thing a quest needs done, as the party knows it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    done: bool = False


class Entity(BaseModel):
    """Someone or something the story keeps track of. A secret one appears only in the GM's
    context until it is revealed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    game_id: UUID
    id: str
    kind: EntityKind
    name: str
    summary: str
    secret: bool = False
    status: EntityStatus = EntityStatus.ACTIVE
    attitude: Attitude | None = None  # people: how they feel; factions: the party's standing
    place_id: str | None = None  # where a person or faction is
    faction_id: str | None = None  # people: the faction they belong to
    steps: tuple[QuestStep, ...] = ()  # quests: what's needed, in the order it was learnt
    sheet: CharacterSheet | None = None  # people who can be rolled against or recruited
    shop: dict[str, int] | None = None  # a merchant's wares: item id -> count left (0: sold out)
    created_turn: int
    updated_turn: int


ATTITUDES: Final = tuple(Attitude)  # warmest first


def leaning(person: Entity, faction: Entity | None) -> Attitude:
    """How a person treats the party: their own attitude (neutral if none), moved one step
    toward the party's standing with their faction."""
    own = person.attitude or Attitude.NEUTRAL
    if faction is None or faction.attitude is None:
        return own
    i, j = ATTITUDES.index(own), ATTITUDES.index(faction.attitude)
    return ATTITUDES[i + (j > i) - (j < i)]


def names_a_secret(text: str, entities: Iterable[Entity]) -> bool:
    """A summary that names a secret entity is kept secret, whatever the keeper was told."""
    lowered = text.lower()
    return any(e.secret and (e.name.lower() in lowered or e.id in lowered) for e in entities)


SENTENCE_ENDS: Final = '.!?\n@"\u201c'  # after these, a word starts a sentence or a line
ARTICLES: Final = ("the", "a", "an")  # "the smuggler" becomes "someone", not "the someone"
MIN_REDACTED = 3  # shorter names ("Ox") are too likely to be ordinary words
UNNAMED: Final[Mapping[EntityKind, str]] = {
    EntityKind.PERSON: "someone",
    EntityKind.PLACE: "somewhere",
    EntityKind.FACTION: "some faction",
    EntityKind.THREAD: "something",
    EntityKind.QUEST: "something",
}


class SecretNames:
    """Takes the names of secret entities out of text the player will read: a model told
    never to mention a secret can still be talked into it. A name is matched as whole
    words, in any case, with an article before it ("the smuggler" becomes "someone"). A
    secret that shares its name with an entity the party knows can't be told apart from
    it, so it is left alone."""

    def __init__(self, entities: Iterable[Entity]) -> None:
        listed = list(entities)
        known = {e.name.strip().casefold() for e in listed if not e.secret}
        names: dict[str, str] = {}
        for e in listed:
            name = " ".join(e.name.split())
            if e.secret and len(name) >= MIN_REDACTED and name.casefold() not in known:
                names.setdefault(name.casefold(), UNNAMED[e.kind])
        self._names = names
        # what a stream may be in the middle of: a name, or an article and a name
        self._starts = [*names, *(f"{a} {n}" for a in ARTICLES for n in names)]
        self._longest = max((len(n) for n in self._starts), default=0)
        alternatives = "|".join(
            r"\s+".join(re.escape(word) for word in name.split())
            for name in sorted(names, key=len, reverse=True)
        )
        articles = "|".join(ARTICLES)
        self._pattern = (
            re.compile(rf"(?<!\w)(?:(?:{articles})\s+)?(?:{alternatives})(?!\w)", re.IGNORECASE)
            if names
            else None
        )

    def _unnamed(self, matched: str) -> str:
        words = matched.casefold().split()
        whole = " ".join(words)
        return self._names.get(whole) or self._names[" ".join(words[1:])]

    def __bool__(self) -> bool:
        return self._pattern is not None

    def redact(self, text: str, before: str = "") -> str:
        """`text` without secret names; `before` is what came just ahead of it (a stream's
        earlier chunks), so a sentence's first word is still capitalised."""
        if self._pattern is None:
            return text

        def unnamed(m: re.Match[str]) -> str:
            word = self._unnamed(m.group(0))
            ahead = (before + text[: m.start()]).rstrip(" \t")
            return word.capitalize() if not ahead or ahead[-1] in SENTENCE_ENDS else word

        return self._pattern.sub(unnamed, text)

    def held(self, text: str) -> int:
        """How many characters at the end of `text` might begin a secret name (a stream
        holds them back until the next chunk shows what they are)."""
        if self._pattern is None:
            return 0
        lowered = text.casefold()
        for n in range(min(self._longest, len(text)), 0, -1):
            tail = re.sub(r"\s+", " ", lowered[-n:])
            starts_word = n == len(text) or not text[-n - 1].isalnum()
            if (
                starts_word
                and tail[:1].isalnum()
                and any(name.startswith(tail) for name in self._starts)
            ):
                return n
        return 0
