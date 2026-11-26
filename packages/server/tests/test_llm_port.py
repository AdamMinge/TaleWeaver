import pytest
from llm_fakes import ScriptedLLM
from pydantic import BaseModel
from taleweaver_server.application.schema import strict_json_schema
from taleweaver_server.domain.llm import (
    ChatMessage,
    LLMCutOffError,
    LLMError,
    LLMRefusalError,
    LLMUnavailableError,
    LLMUsage,
    LookupTool,
    ModelCall,
    Prompt,
    SystemBlock,
)


class Inner(BaseModel):
    name: str
    level: int | None


class Outer(BaseModel):
    title: str
    items: list[Inner]
    note: Inner | None


CALL = ModelCall(role="decide", model="m", effort="low", max_tokens=100)
PROMPT = Prompt(system=(SystemBlock("rules", cache=True),), messages=(ChatMessage("user", "hi"),))


def walk(node: object):  # type: ignore[no-untyped-def]
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


def test_strict_schema_closes_objects_and_requires_all() -> None:
    schema = strict_json_schema(Outer)
    objects = [n for n in walk(schema) if n.get("type") == "object"]
    assert objects, schema
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])


def test_strict_schema_rejects_defaults() -> None:
    class WithDefault(BaseModel):
        x: int = 3

    with pytest.raises(TypeError, match="x"):
        strict_json_schema(WithDefault)


def test_usage_adds() -> None:
    total = LLMUsage(10, 5, 1, 2) + LLMUsage(1, 1)
    assert total == LLMUsage(11, 6, 1, 2)


class Lookup(BaseModel):
    query: str


async def test_scripted_llm_structured_runs_tools_then_returns() -> None:
    seen: list[str] = []

    async def find(arg: BaseModel) -> str:
        assert isinstance(arg, Lookup)
        seen.append(arg.query)
        return "wolf"

    tool = LookupTool(name="find", description="find content", input_model=Lookup, run=find)
    llm = ScriptedLLM([[("tool", "find", {"query": "grey beast"}), Inner(name="x", level=1)]])
    result = await llm.structured(CALL, PROMPT, Inner, tools=[tool])
    assert result.value == Inner(name="x", level=1)
    assert seen == ["grey beast"]
    assert llm.calls == [(CALL, PROMPT)]


async def test_scripted_llm_stream_chunks_and_errors() -> None:
    llm = ScriptedLLM(["Rain on the river.", LLMUnavailableError()])
    chunks: list[str] = []

    async def on_text(text: str) -> None:
        chunks.append(text)

    streamed = await llm.stream_text(CALL, PROMPT, on_text)
    assert "".join(chunks) == streamed.text == "Rain on the river."
    assert len(chunks) == 3
    with pytest.raises(LLMUnavailableError):
        await llm.stream_text(CALL, PROMPT, on_text)


def test_llm_error_messages_are_player_safe() -> None:
    assert "try again" in LLMError().player_message
    assert LLMUnavailableError().retryable and not LLMRefusalError("cyber").retryable
    assert LLMRefusalError("cyber").category == "cyber"
    assert isinstance(LLMCutOffError(), LLMError)
