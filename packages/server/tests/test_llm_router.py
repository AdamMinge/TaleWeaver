"""One client per provider set up; each call goes to the provider its model names."""

import pytest
from llm_fakes import ScriptedLLM
from pydantic import BaseModel
from taleweaver_server.adapters.llm.router import RoutedLLM
from taleweaver_server.domain.llm import ChatMessage, LLMError, ModelCall, Prompt, SystemBlock

PROMPT = Prompt((SystemBlock("rules"),), (ChatMessage("user", "I wait."),))


class Answer(BaseModel):
    ok: bool


def call(model: str) -> ModelCall:
    return ModelCall(role="decide", model=model, effort="low", max_tokens=100)


def scripted(provider: str, *replies: object) -> ScriptedLLM:
    client = ScriptedLLM(list(replies))
    client.provider = provider
    return client


async def _ignore(text: str) -> None:
    return None


def router() -> tuple[RoutedLLM, ScriptedLLM, ScriptedLLM]:
    local = scripted("local", Answer(ok=True), "Rain.")
    cloud = scripted("openai", "Rain.", Answer(ok=True))
    return RoutedLLM({"local": local, "openai": cloud}, default="openai"), local, cloud


async def test_calls_go_to_the_provider_their_model_names() -> None:
    llm, local, cloud = router()
    await llm.structured(call("local/x"), PROMPT, Answer)
    await llm.stream_text(call("gpt-6-luna"), PROMPT, _ignore)
    assert [c.model for c, _ in local.calls] == ["local/x"]
    assert [c.model for c, _ in cloud.calls] == ["gpt-6-luna"]
    assert llm.provider == "openai" and set(llm.clients) == {"local", "openai"}


async def test_an_unprefixed_model_goes_to_the_default() -> None:
    llm, local, cloud = router()
    await llm.stream_text(call("mystery-model"), PROMPT, _ignore)
    assert len(cloud.calls) == 1 and not local.calls


async def test_an_unavailable_provider_is_an_error_before_anything_is_sent() -> None:
    llm, local, cloud = router()
    with pytest.raises(LLMError, match="anthropic") as e:
        await llm.structured(call("claude-haiku-5-5"), PROMPT, Answer)
    assert not e.value.retryable
    with pytest.raises(LLMError, match="anthropic"):
        await llm.stream_text(call("claude-haiku-5-5"), PROMPT, _ignore)
    assert not local.calls and not cloud.calls


def test_the_default_must_be_one_of_the_clients() -> None:
    with pytest.raises(ValueError, match="local"):
        RoutedLLM({"openai": scripted("openai")}, default="local")
