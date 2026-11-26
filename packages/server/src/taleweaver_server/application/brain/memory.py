"""Memory work done in the background: embedding memory docs for search."""

from taleweaver_server.domain.memory import Job
from taleweaver_server.domain.ports import Embedder, UnitOfWorkFactory

EMBED_BATCH = 64


class EmbedDocs:
    """Give every memory doc without a vector its embedding."""

    def __init__(
        self, uow_factory: UnitOfWorkFactory, embedder: Embedder, *, batch: int = EMBED_BATCH
    ) -> None:
        self._uow_factory, self._embedder, self._batch = uow_factory, embedder, batch

    async def execute(self, batch: int | None = None) -> int:
        """Embed one batch; how many docs it embedded."""
        size = batch or self._batch
        async with self._uow_factory() as uow:
            docs = await uow.memory.unembedded(size)
        if not docs:
            return 0
        vectors = await self._embedder.embed([d.text for d in docs])
        async with self._uow_factory() as uow:
            for doc, vector in zip(docs, vectors, strict=True):
                await uow.memory.set_embedding(doc.id, vector)
            await uow.commit()
        return len(docs)

    async def handle(self, job: Job) -> None:
        """The `embed` job: drain every pending doc (a running job can't re-queue itself)."""
        while await self.execute() == self._batch:
            pass
