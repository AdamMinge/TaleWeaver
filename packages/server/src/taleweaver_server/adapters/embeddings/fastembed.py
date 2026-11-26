"""Local embeddings with fastembed (ONNX, CPU): no API key, no per-call cost.

The model downloads on first use (tens of MB), so nothing loads until then. The ONNX
session's thread safety isn't documented, so calls are serialized.
"""

import asyncio
from collections.abc import Sequence

from fastembed import TextEmbedding

from taleweaver_server.domain.memory import EMBED_DIM

MODEL = "BAAI/bge-small-en-v1.5"


class FastEmbedder:
    def __init__(self, model_name: str = MODEL, cache_dir: str | None = None) -> None:
        self._model_name, self._cache_dir = model_name, cache_dir
        self._model: TextEmbedding | None = None
        self._lock = asyncio.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def _load(self) -> TextEmbedding:
        return TextEmbedding(model_name=self._model_name, cache_dir=self._cache_dir)

    async def _ready(self) -> TextEmbedding:
        if self._model is None:
            self._model = await asyncio.to_thread(self._load)
        return self._model

    @staticmethod
    def _plain(vectors: object) -> list[list[float]]:
        out = [[float(x) for x in v] for v in vectors]  # type: ignore[attr-defined]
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
