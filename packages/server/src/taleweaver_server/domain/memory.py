"""What the GM remembers: facts, scene summaries, and the search index over them."""

import re
from datetime import datetime
from typing import Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

EMBED_DIM: Final = 384  # bge-small-en-v1.5

DocKind = Literal["fact", "summary"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Fact(_Model):
    """Something true in the story; superseded facts are kept but no longer current."""

    id: UUID
    game_id: UUID
    subject_id: str | None  # the entity it is about
    text: str
    secret: bool
    created_turn: int
    superseded_by: UUID | None = None


class MemoryDoc(_Model):
    """One searchable piece of memory: a current fact or a scene summary."""

    id: UUID
    game_id: UUID
    kind: DocKind
    fact_id: UUID | None
    text: str
    secret: bool
    turn_from: int
    turn_to: int
    created_at: datetime


RRF_K: Final = 60
MIN_WORD: Final = 3
MAX_WORDS: Final = 16
SEARCH_DEPTH: Final = 20  # candidates per ranking before fusion


# Words that would match almost anything (English: the language most games are told in).
STOP_WORDS: Final = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "about",
        "from",
        "into",
        "onto",
        "that",
        "this",
        "these",
        "those",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "you",
        "your",
        "yours",
        "are",
        "was",
        "were",
        "his",
        "her",
        "hers",
        "its",
        "our",
        "ours",
        "they",
        "them",
        "their",
        "have",
        "has",
        "had",
        "not",
        "but",
        "all",
        "any",
        "can",
        "will",
        "would",
        "should",
        "could",
        "than",
        "then",
        "there",
        "here",
        "when",
        "where",
        "how",
        "why",
        "ask",
        "tell",
        "say",
        "said",
        "get",
        "got",
        "let",
        "just",
        "also",
        "very",
    }
)


def search_words(text: str) -> list[str]:
    """The words a search looks for: lowercase letters and digits, three or more long, and
    not a filler word."""
    words: list[str] = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if len(word) >= MIN_WORD and word not in STOP_WORDS and word not in words:
            words.append(word)
    return words[:MAX_WORDS]


def fuse_ranks(rankings: list[list[UUID]], limit: int) -> list[UUID]:
    """Reciprocal rank fusion: each list adds 1/(60 + rank) to the ids it ranks."""
    scores: dict[UUID, float] = {}
    for ranking in rankings:
        for rank, id in enumerate(ranking, 1):
            scores[id] = scores.get(id, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(scores, key=lambda id: -scores[id])[:limit]


JobKind = Literal["memory_pass", "embed", "recap", "picture"]
JobStatus = Literal["queued", "running", "done", "failed"]


class Job(_Model):
    """Background work, keyed per game: one unfinished job per (kind, game, key)."""

    id: UUID
    kind: JobKind
    game_id: UUID | None  # None: not about one game (embedding)
    key: str
    payload: dict[str, Any]
    status: JobStatus
    attempts: int
    run_after: datetime
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    priority: int = 0  # lower runs first: a batch waits behind everything else
