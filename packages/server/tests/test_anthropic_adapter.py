"""The Anthropic adapter against a stand-in SDK client that records every request."""

import json
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.anthropic import AnthropicLLM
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

OPUS = ModelCall(role="decide", model="claude-opus-5-5", effort="medium", max_tokens=4000)
HAIKU = ModelCall(role="memory", model="claude-haiku-5-5", effort="low", max_tokens=1000)
PROMPT = Prompt(
    system=(
        SystemBlock("rules", cache=True),
        SystemBlock("setting", cache=True),
        SystemBlock("today"),
    ),
    messages=(ChatMessage("user", "I look around."),),
)


class Plan(BaseModel):
    intent: str
    roll: bool


def usage(i: int = 100, o: int = 20, r: int | None = 50, w: int | None = 5) -> SimpleNamespace:
    return SimpleNamespace(
        input_tokens=i, output_tokens=o, cache_read_input_tokens=r, cache_creation_input_tokens=w
    )


def text(t: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=t)


def tool_use(id: str, name: str, args: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id, name=name, input=args)


def message(
    *content: SimpleNamespace,
    stop: str = "end_turn",
    model: str = "claude-opus-5-5",
    details: Any = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        content=list(content), stop_reason=stop, stop_details=details, usage=usage(), model=model
    )


class FakeStream:
    def __init__(self, chunks: list[str], final: SimpleNamespace) -> None:
        self.chunks, self.final = chunks, final

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    @property
    def text_stream(self) -> AsyncIterator[str]:
        async def gen() -> AsyncIterator[str]:
            for c in self.chunks:
                yield c

        return gen()

    async def get_final_message(self) -> SimpleNamespace:
        return self.final


class FakeSDK:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = replies
        self.requests: list[dict[str, Any]] = []

        async def create(**kwargs: Any) -> Any:
            self.requests.append(kwargs)
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        def stream(**kwargs: Any) -> Any:
            self.requests.append(kwargs)
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create, stream=stream))


def adapter(*replies: Any) -> tuple[AnthropicLLM, FakeSDK]:
    sdk = FakeSDK(list(replies))
    return AnthropicLLM(sdk), sdk  # type: ignore[arg-type]


async def test_request_shape_effort_caching_no_thinking_and_fallbacks() -> None:
    llm, sdk = adapter(
        message(text('{"intent": "look", "roll": false}')),
        message(text('{"intent": "x", "roll": true}')),
    )
    await llm.structured(OPUS, PROMPT, Plan)
    await llm.structured(HAIKU, PROMPT, Plan)
    opus, haiku = sdk.requests
    assert opus["model"] == "claude-opus-5-5" and opus["max_tokens"] == 4000
    assert opus["output_config"]["effort"] == "medium"
    assert opus["output_config"]["format"]["type"] == "json_schema"
    assert [b.get("cache_control") for b in opus["system"]] == [None, {"type": "ephemeral"}, None]
    assert opus["messages"] == [{"role": "user", "content": "I look around."}]
    for forbidden in ("thinking", "temperature", "tool_choice"):
        assert forbidden not in opus
    assert opus["fallbacks"] == "default" and opus["betas"] == ["server-side-fallback-2026-07-01"]
    assert "fallbacks" not in haiku and "betas" not in haiku


async def test_structured_reply_parses_and_sums_usage() -> None:
    llm, _ = adapter(message(text('{"intent": "look", "roll": true}'), model="claude-opus-4-8"))
    result = await llm.structured(OPUS, PROMPT, Plan)
    assert result.value == Plan(intent="look", roll=True)
    assert result.usage == LLMUsage(100, 20, 50, 5)
    assert result.model == "claude-opus-4-8"


class Find(BaseModel):
    query: str


async def test_lookup_tool_round_trip_and_errors_go_back_as_is_error() -> None:
    async def find(arg: BaseModel) -> str:
        assert isinstance(arg, Find)
        if arg.query == "boom":
            raise RuntimeError("database fell over")
        return f"found {arg.query}"

    tool = LookupTool(
        name="find_content", description="look up content", input_model=Find, run=find
    )
    llm, sdk = adapter(
        message(
            tool_use("t1", "find_content", {"query": "wolf"}),
            tool_use("t2", "find_content", {"query": "boom"}),
            tool_use("t3", "find_content", {"wrong": 1}),
            stop="tool_use",
        ),
        message(text('{"intent": "fight", "roll": true}')),
    )
    result = await llm.structured(OPUS, PROMPT, Plan, tools=[tool])
    assert result.value.intent == "fight"
    assert result.usage == LLMUsage(200, 40, 100, 10)
    first, second = sdk.requests
    assert first["tools"][0]["name"] == "find_content" and first["tools"][0]["strict"] is True
    results = second["messages"][-1]["content"]
    assert second["messages"][-1]["role"] == "user"
    assert [(r["tool_use_id"], r.get("is_error", False)) for r in results] == [
        ("t1", False),
        ("t2", True),
        ("t3", True),
    ]
    assert results[0]["content"] == "found wolf"
    assert "database fell over" not in json.dumps([r["content"] for r in results])


async def test_round_cap() -> None:
    async def find(arg: BaseModel) -> str:
        return "again"

    tool = LookupTool(name="find_content", description="d", input_model=Find, run=find)
    loops = [
        message(tool_use(f"t{i}", "find_content", {"query": "x"}), stop="tool_use")
        for i in range(5)
    ]
    llm, sdk = adapter(*loops)
    with pytest.raises(LLMError, match="too long"):
        await llm.structured(OPUS, PROMPT, Plan, tools=[tool])
    assert len(sdk.requests) == 4


@pytest.mark.parametrize(
    "body", ['{"intent": "look"}', "not json", '{"intent": "look", "roll": "maybe"}']
)
async def test_bad_json_is_llm_error(body: str) -> None:
    llm, _ = adapter(message(text(body)))
    with pytest.raises(LLMError):
        await llm.structured(OPUS, PROMPT, Plan)


def status_error(cls: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    response = httpx2.Response(
        code, request=httpx2.Request("POST", "https://api.example/v1/messages")
    )
    return cls("boom", response=response, body=None)


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (message(stop="refusal", details=SimpleNamespace(category="cyber")), LLMRefusalError),
        (message(text('{"intent": "lo'), stop="max_tokens"), LLMCutOffError),
        (status_error(anthropic.RateLimitError, 429), LLMUnavailableError),
        (status_error(anthropic.InternalServerError, 500), LLMUnavailableError),
        (
            anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.example")),
            LLMUnavailableError,
        ),
        (status_error(anthropic.BadRequestError, 400), LLMError),
    ],
)
async def test_refusal_cut_off_and_sdk_errors_map_to_typed_errors(
    reply: Any, error: type[LLMError]
) -> None:
    llm, _ = adapter(reply)
    with pytest.raises(error) as e:
        await llm.structured(OPUS, PROMPT, Plan)
    assert type(e.value) is error
    if isinstance(e.value, LLMRefusalError):
        assert e.value.category == "cyber"


async def test_stream_text_streams_chunks_and_reports_usage() -> None:
    final = message(text("Rain on the river."))
    llm, sdk = adapter(FakeStream(["Rain ", "on the ", "river."], final))
    seen: list[str] = []

    async def on_text(t: str) -> None:
        seen.append(t)

    streamed = await llm.stream_text(OPUS, PROMPT, on_text)
    assert seen == ["Rain ", "on the ", "river."]
    assert (streamed.text, streamed.usage, streamed.model) == (
        "Rain on the river.",
        LLMUsage(100, 20, 50, 5),
        "claude-opus-5-5",
    )
    assert "format" not in sdk.requests[0]["output_config"]


async def test_stream_refusal_is_typed() -> None:
    llm, _ = adapter(FakeStream(["Hm"], message(stop="refusal")))

    async def on_text(t: str) -> None:
        return None

    with pytest.raises(LLMRefusalError):
        await llm.stream_text(OPUS, PROMPT, on_text)
