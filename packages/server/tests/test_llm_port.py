import json
from typing import Annotated, Literal

import pytest
from llm_fakes import ScriptedLLM
from pydantic import BaseModel, Field
from schema_helpers import ALLOWED_KEYS, schema_nodes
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


class Bounded(BaseModel):
    hp: int = Field(ge=0, le=99)
    name: str = Field(max_length=40)
    tags: list[str] = Field(min_length=1, max_length=5)
    seen: list[Inner] = Field(min_length=2)


def test_strict_schema_moves_unsupported_constraints_into_descriptions() -> None:
    schema = strict_json_schema(Bounded)
    for node in schema_nodes(schema):
        assert set(node) <= ALLOWED_KEYS, node
        assert node.get("minItems", 0) in (0, 1), node
    props = schema["properties"]
    assert "minimum: 0" in props["hp"]["description"]
    assert "maximum: 99" in props["hp"]["description"]
    assert "maxLength: 40" in props["name"]["description"]
    assert props["tags"]["minItems"] == 1 and "maxItems: 5" in props["tags"]["description"]
    assert "minItems: 2" in props["seen"]["description"]
    assert Bounded.model_json_schema()["properties"]["hp"]["minimum"] == 0  # not mutated


def test_strict_schema_drops_the_discriminator_annotation() -> None:
    class Cat(BaseModel):
        kind: Literal["cat"]

    class Dog(BaseModel):
        kind: Literal["dog"]

    class Pet(BaseModel):
        pet: Annotated[Cat | Dog, Field(discriminator="kind")]

    assert "discriminator" in json.dumps(Pet.model_json_schema())
    assert "discriminator" not in json.dumps(strict_json_schema(Pet))


def test_strict_schema_rejects_shapes_the_api_cannot_express() -> None:
    class Pair(BaseModel):
        roll: tuple[int, str]

    class Counts(BaseModel):
        by_item: dict[str, int]

    with pytest.raises(TypeError, match="roll"):
        strict_json_schema(Pair)
    with pytest.raises(TypeError, match="by_item"):
        strict_json_schema(Counts)


def test_strict_schema_walks_structure_not_key_names() -> None:
    class Odd(BaseModel):
        properties: list[str]
        type: str

    schema = strict_json_schema(Odd)
    assert schema["required"] == ["properties", "type"]
    assert schema["properties"]["properties"]["type"] == "array"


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


def test_strict_schema_writes_const_as_a_one_value_enum() -> None:
    class Tagged(BaseModel):
        kind: Literal["cat"]

    schema = strict_json_schema(Tagged)
    assert "const" not in json.dumps(schema)
    assert schema["properties"]["kind"]["enum"] == ["cat"]


def test_strict_schema_keeps_the_type_beside_an_enum() -> None:
    class Tagged(BaseModel):
        kind: Literal["cat", "dog"]
        single: Literal["cat"]

    props = strict_json_schema(Tagged)["properties"]
    assert props["kind"] == {"type": "string", "enum": ["cat", "dog"], "title": "Kind"}
    assert props["single"]["type"] == "string" and props["single"]["enum"] == ["cat"]


def test_local_names_carry_their_provider() -> None:
    from taleweaver_server.domain.llm import local_name, provider_named_by

    assert provider_named_by("local/qwen3:8b") == "local"
    assert local_name("local/qwen3:8b") == "qwen3:8b"
    assert local_name("qwen3:8b") == "qwen3:8b"
