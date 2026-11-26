"""Opt-in: the real embedding model (downloads it once, roughly 70-130 MB).

TALEWEAVER_LIVE_EMBED=1 uv run pytest -m live packages/server/tests/test_live_embed.py
"""

import math
import os

import pytest
from taleweaver_server.adapters.embeddings.fastembed import FastEmbedder
from taleweaver_server.domain.memory import EMBED_DIM

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("TALEWEAVER_LIVE_EMBED") != "1", reason="live test not enabled"
    ),
]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


async def test_live_fastembed_vectors_are_meaningful() -> None:
    embedder = FastEmbedder()
    rain, river, debt = await embedder.embed(
        ["rain on the river", "the river in the rain", "a debt owed to the guild"]
    )
    assert len(rain) == EMBED_DIM
    assert cosine(rain, river) > cosine(rain, debt)
    query = await embedder.embed_query("who owes money?")
    assert cosine(query, debt) > cosine(query, rain)
