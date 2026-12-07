from decimal import Decimal

import pytest
from fakes import PlainHasher, memory_uow_factory
from taleweaver_server.adapters.llm.anthropic import AnthropicLLM
from taleweaver_server.config import load_settings
from taleweaver_server.entrypoints.wiring import build_llm, build_services

BASE = {
    "database_url": "postgresql+asyncpg://u:p@h/db",
    "token_secret": "t" * 40,
    "_env_file": None,
}


def test_build_llm_without_key_is_none() -> None:
    assert build_llm(load_settings(**BASE)) is None
    assert (
        build_llm(load_settings(**BASE, llm_provider="none", anthropic_api_key="sk-test")) is None
    )


def test_build_llm_with_key_builds_anthropic() -> None:
    llm = build_llm(load_settings(**BASE, anthropic_api_key="sk-test-not-real"))
    assert isinstance(llm, AnthropicLLM)
    assert "sk-test-not-real" not in repr(llm)


def test_services_expose_models_and_check_spend() -> None:
    settings = load_settings(
        **BASE,
        main_model="claude-opus-5-5",
        cheap_model="claude-haiku-5-5",
        default_daily_limit_usd=Decimal("3.00"),
    )
    services = build_services(settings, memory_uow_factory(), PlainHasher())
    assert services.live.snapshot.models == ("claude-opus-5-5", "claude-haiku-5-5")
    assert services.llm is None
    assert services.check_spend is not None


def test_build_embedder_none_and_fastembed() -> None:
    from taleweaver_server.adapters.embeddings.fastembed import FastEmbedder
    from taleweaver_server.config import load_settings
    from taleweaver_server.entrypoints.wiring import build_embedder

    def settings(**over: object):  # type: ignore[no-untyped-def]
        return load_settings(
            database_url="postgresql+asyncpg://u:p@h/d",
            token_secret="t" * 40,
            _env_file=None,
            **over,
        )

    assert build_embedder(settings(embedder="none")) is None
    embedder = build_embedder(settings(embed_cache_dir="/models"))
    assert isinstance(embedder, FastEmbedder)
    assert embedder.loaded is False  # nothing downloads until the first embedding


def test_models_follow_the_provider() -> None:
    from taleweaver_server.entrypoints.wiring import models_for

    assert models_for(load_settings(**BASE, llm_provider="openai")) == (
        "gpt-6.2-astra",
        "gpt-6-luna",
    )
    assert models_for(load_settings(**BASE)) == ("claude-opus-5-5", "claude-haiku-5-5")
    chosen = load_settings(**BASE, llm_provider="openai", main_model="gpt-6.2-sol")
    assert models_for(chosen) == ("gpt-6.2-sol", "gpt-6-luna")
    services = build_services(chosen, memory_uow_factory(), PlainHasher())
    assert services.live.snapshot.models == ("gpt-6.2-sol", "gpt-6-luna")


def test_build_llm_openai_with_and_without_a_key(caplog: pytest.LogCaptureFixture) -> None:
    from taleweaver_server.adapters.llm.openai import OpenAILLM

    llm = build_llm(
        load_settings(**BASE, llm_provider="openai", openai_api_key="test-key-not-real")
    )
    assert isinstance(llm, OpenAILLM) and llm.provider == "openai"
    with caplog.at_level("INFO"):
        missing = build_llm(load_settings(**BASE, llm_provider="openai", openai_api_key=""))
    assert missing is None
    assert "TALEWEAVER_OPENAI_API_KEY" in caplog.text and "test-key-not-real" not in caplog.text


@pytest.mark.parametrize("with_generator", [True, False])
async def test_the_worker_makes_pictures_only_with_a_generator(with_generator: bool) -> None:
    from fakes import FakeImageGenerator, MemoryStore
    from picture_helpers import picture_world
    from taleweaver_server.application.pictures.making import queue_picture
    from taleweaver_server.domain.pictures import PictureKey
    from taleweaver_server.entrypoints.wiring import build_worker

    store = MemoryStore()
    factory = memory_uow_factory(store)
    settings = load_settings(
        database_url="postgresql+asyncpg://u:p@h/db", token_secret="dev", llm_provider="none"
    )
    images = FakeImageGenerator() if with_generator else None
    services = build_services(settings, factory, PlainHasher(), images=images)
    await picture_world(factory)
    key = PictureKey.of("pack", "base", "creature", "wolf")
    async with factory() as uow:
        await queue_picture(uow, key, now=services.clock())
        await uow.commit()
    await build_worker(services, factory, {"picture"}).execute()
    assert (key.text in store.data.pictures) is with_generator


def test_build_images_is_off_without_a_url_and_comfyui_with_one() -> None:
    from taleweaver_server.adapters.images.comfyui import ComfyUI
    from taleweaver_server.entrypoints.wiring import build_images

    base = {"database_url": "postgresql+asyncpg://u:p@h/db", "token_secret": "dev"}
    assert build_images(load_settings(**base)) is None
    on = build_images(
        load_settings(
            **base, images_url="http://comfyui:8188", images_checkpoint="juggernaut.safetensors"
        )
    )
    assert isinstance(on, ComfyUI) and on.checkpoint == "juggernaut.safetensors"
