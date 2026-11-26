"""The Anthropic adapter driving the real SDK over a mock HTTP transport: request bodies,
SSE parsing and error building are the SDK's own, so these catch what a stand-in can't."""

import json
from collections.abc import AsyncIterator
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.anthropic import AnthropicLLM
from taleweaver_server.domain.llm import (
    ChatMessage,
    LLMCutOffError,
    LLMUnavailableError,
    LLMUsage,
    LookupTool,
    ModelCall,
    ModelUsage,
    Prompt,
    SystemBlock,
)

OPUS = ModelCall(role="decide", model="claude-opus-5-5", effort="medium", max_tokens=4000)
PROMPT = Prompt(system=(SystemBlock("rules", cache=True),), messages=(ChatMessage("user", "hi"),))


class Plan(BaseModel):
    intent: str


class Find(BaseModel):
    query: str


def usage(i: int, o: int, iterations: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "input_tokens": i,
        "output_tokens": o,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
    }
    if iterations is not None:
        raw["iterations"] = iterations
    return raw


def iteration(kind: str, model: str, i: int, o: int) -> dict[str, Any]:
    return {"type": kind, "model": model, **usage(i, o)}


def message(
    content: list[dict[str, Any]],
    stop: str | None,
    *,
    model: str = "claude-opus-5-5",
    use: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "stop_details": None,
        "usage": use or usage(10, 5),
    }


def sse(*events: tuple[str, dict[str, Any]]) -> bytes:
    return b"".join(
        f"event: {name}\ndata: {json.dumps(data)}\n\n".encode() for name, data in events
    )


START = ("message_start", {"type": "message_start", "message": message([], None, use=usage(50, 1))})
BLOCK = (
    "content_block_start",
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
)
DELTA = (
    "content_block_delta",
    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Rain"}},
)


class Wire:
    def __init__(self, *replies: httpx2.Response) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return self.replies.pop(0)

    def llm(self) -> AnthropicLLM:
        client = anthropic.AsyncAnthropic(
            api_key="test-key-not-real",
            base_url="http://wire.test",
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(self)),
        )
        return AnthropicLLM(client)


def streamed(body: bytes | httpx2.AsyncByteStream) -> httpx2.Response:
    headers = {"content-type": "text/event-stream"}
    if isinstance(body, bytes):
        return httpx2.Response(200, headers=headers, content=body)
    return httpx2.Response(200, headers=headers, stream=body)


async def ignore(text: str) -> None:
    return None


async def test_mid_stream_overloaded_event_is_retryable() -> None:
    error = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    wire = Wire(streamed(sse(START, BLOCK, DELTA, ("error", error))))
    with pytest.raises(LLMUnavailableError) as e:
        await wire.llm().stream_text(OPUS, PROMPT, ignore)
    assert e.value.retryable


async def test_mid_stream_connection_drop_is_retryable_and_bills_what_was_seen() -> None:
    class Dropped(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield sse(START, BLOCK, DELTA)
            raise httpx2.RemoteProtocolError("peer closed connection")

    wire = Wire(streamed(Dropped()))
    with pytest.raises(LLMUnavailableError) as e:
        await wire.llm().stream_text(OPUS, PROMPT, ignore)
    assert e.value.billed == (ModelUsage("claude-opus-5-5", LLMUsage(50, 1)),)


async def test_fallback_served_reply_bills_each_attempt_at_its_own_model() -> None:
    use = usage(
        30,
        8,
        [
            iteration("message", "claude-opus-5-5", 40, 3),  # declined
            iteration("fallback_message", "claude-opus-5", 30, 8),  # served
        ],
    )
    reply = message([{"type": "text", "text": '{"intent": "go"}'}], "end_turn", use=use)
    wire = Wire(httpx2.Response(200, json=reply | {"model": "claude-opus-5"}))
    result = await wire.llm().structured(OPUS, PROMPT, Plan)
    assert result.model == "claude-opus-5"
    assert result.billed == (
        ModelUsage("claude-opus-5-5", LLMUsage(40, 3)),
        ModelUsage("claude-opus-5", LLMUsage(30, 8)),
    )
    sent = wire.requests[0]
    assert sent.headers["anthropic-beta"] == "server-side-fallback-2026-07-01"
    assert json.loads(sent.content)["fallbacks"] == "default"


async def test_a_failed_call_carries_every_round_it_paid_for() -> None:
    async def find(arg: BaseModel) -> str:
        return "found"

    tool = LookupTool(name="find", description="d", input_model=Find, run=find)
    lookup = message(
        [{"type": "tool_use", "id": "t1", "name": "find", "input": {"query": "x"}}], "tool_use"
    )
    cut = message([{"type": "text", "text": '{"intent": "g'}], "max_tokens", use=usage(20, 4000))
    wire = Wire(httpx2.Response(200, json=lookup), httpx2.Response(200, json=cut))
    with pytest.raises(LLMCutOffError) as e:
        await wire.llm().structured(OPUS, PROMPT, Plan, tools=[tool])
    assert e.value.billed == (ModelUsage("claude-opus-5-5", LLMUsage(30, 4005)),)
