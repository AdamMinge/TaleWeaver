"""Local embeddings with fastembed (ONNX, CPU): no API key, no per-call cost.

The model downloads on first use (about 65 MB), so nothing loads until then; the API warms
it in the background at start-up. A failed load (no network) isn't retried on every call:
it backs off for a while. The ONNX session's thread safety isn't documented, so calls are
serialized.
"""

import asyncio
import logging
import time
from collections.abc import Iterable, Sequence

from fastembed import TextEmbedding

from taleweaver_server.domain.memory import EMBED_DIM

MODEL = "BAAI/bge-small-en-v1.5"
LOAD_RETRY_SECONDS = 300  # after a failed load, don't try again for this long
log = logging.getLogger(__name__)


class FastEmbedder:
    def __init__(self, model_name: str = MODEL, cache_dir: str | None = None) -> None:
        self._model_name, self._cache_dir = model_name, cache_dir
        self._model: TextEmbedding | None = None
        self._failed_at: float | None = None
        self._lock = asyncio.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _load(self) -> TextEmbedding:
        return TextEmbedding(model_name=self._model_name, cache_dir=self._cache_dir)

    async def _ready(self) -> TextEmbedding:
        if self._model is not None:
            return self._model
        if self._failed_at is not None and time.monotonic() - self._failed_at < LOAD_RETRY_SECONDS:
            raise RuntimeError("the embedding model is unavailable for now")
        try:
            self._model = await asyncio.to_thread(self._load)
        except Exception:
            self._failed_at = time.monotonic()
            raise
        self._failed_at = None
        return self._model

    async def warm(self) -> None:
        """Load the model now, so no turn pays for it; never raises."""
        try:
            async with self._lock:
                await self._ready()
        except Exception:
            log.warning("the embedding model couldn't load; memory search uses words for now")

    @staticmethod
    def _plain(vectors: Iterable[Iterable[float]]) -> list[list[float]]:
        out = [[float(x) for x in v] for v in vectors]
        if any(len(v) != EMBED_DIM for v in out):
            raise ValueError(f"expected {EMBED_DIM}-dimension vectors")
        return out

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        async with self._lock:
            model = await self._ready()
            return await asyncio.to_thread(lambda: self._plain(model.passage_embed(list(texts))))

    async def embed_query(self, text: str) -> list[float]:
        async with self._lock:
            model = await self._ready()
            return (await asyncio.to_thread(lambda: self._plain(model.query_embed(text))))[0]
