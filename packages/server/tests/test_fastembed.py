"""The fastembed adapter's failure handling (no model is ever loaded here)."""

import pytest
from taleweaver_server.adapters.embeddings import fastembed as module
from taleweaver_server.adapters.embeddings.fastembed import FastEmbedder


async def test_a_failed_load_backs_off_instead_of_retrying_every_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loads = []

    def broken(self: FastEmbedder):  # type: ignore[no-untyped-def]
        loads.append(1)
        raise OSError("no network")

    monkeypatch.setattr(FastEmbedder, "_load", broken)
    embedder = FastEmbedder()
    with pytest.raises(OSError):
        await embedder.embed_query("rain")
    with pytest.raises(RuntimeError, match="unavailable"):
        await embedder.embed_query("rain")  # within the back-off: no second download
    assert loads == [1]
    monkeypatch.setattr(module, "LOAD_RETRY_SECONDS", 0)
    with pytest.raises(OSError):
        await embedder.embed_query("rain")
    assert loads == [1, 1]


async def test_warm_up_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(self: FastEmbedder):  # type: ignore[no-untyped-def]
        raise OSError("no network")

    monkeypatch.setattr(FastEmbedder, "_load", broken)
    await FastEmbedder().warm()
