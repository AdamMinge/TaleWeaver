"""The OpenAI adapter driving the real SDK over a mock HTTP transport: request bodies, SSE
parsing and error building are the SDK's own."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx2
import openai
import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.openai import OpenAILLM
from taleweaver_server.domain.llm import (
    ChatMessage,
    LLMCutOffError,
    LLMError,
    LLMRefusalError,
    LLMUnavailableError,
    LLMUsage,
    LookupTool,
    ModelCall,
    ModelUsage,
    Prompt,
    SystemBlock,
)

KEY = "test-key-not-real"
ASTRA = ModelCall(role="decide", model="gpt-6.2-astra", effort="medium", max_tokens=4000)
PROMPT = Prompt(
    system=(SystemBlock("rules"), SystemBlock("setting", cache=True)),
    messages=(ChatMessage("user", "I look around."),),
)


class Plan(BaseModel):
    intent: str


class Find(BaseModel):
    query: str


def usage(i: int = 1000, cached: int = 600, o: int = 50) -> dict[str, Any]:
    return {
        "input_tokens": i,
        "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": 0},
        "output_tokens": o,
        "output_tokens_details": {"reasoning_tokens": 10},
        "total_tokens": i + o,
    }


def text_message(text: str) -> dict[str, Any]:
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def call(id: str, name: str, args: str) -> dict[str, Any]:
    return {
        "type": "function_call",
        "id": f"fc_{id}",
        "call_id": id,
        "name": name,
        "arguments": args,
        "status": "completed",
    }


REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"}


def response(
    output: list[dict[str, Any]],
    *,
    status: str = "completed",
    reason: str | None = None,
    model: str = "gpt-6.2-astra",
    use: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 0,
        "model": model,
        "status": status,
        "incomplete_details": {"reason": reason} if reason else None,
        "error": None,
        "output": output,
        "usage": use or usage(),
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }


class Wire:
    def __init__(self, *replies: httpx2.Response) -> None:
        self.replies = list(replies)
        self.bodies: list[dict[str, Any]] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        return self.replies.pop(0)

    def llm(self) -> OpenAILLM:
        client = openai.AsyncOpenAI(
            api_key=KEY,
            base_url="http://wire.test/v1",
            max_retries=0,
            http_client=openai.DefaultAsyncHttpx2Client(transport=httpx2.MockTransport(self)),
        )
        return OpenAILLM(client)


def ok(body: dict[str, Any]) -> httpx2.Response:
    return httpx2.Response(200, json=body)


async def test_request_shape() -> None:
    wire = Wire(ok(response([text_message('{"intent": "look"}')])))
    await wire.llm().structured(ASTRA, PROMPT, Plan)
    (body,) = wire.bodies
    assert body["model"] == "gpt-6.2-astra" and body["instructions"] == "rules\n\nsetting"
    assert body["input"] == [{"role": "user", "content": "I look around."}]
    assert body["max_output_tokens"] == 4000 and body["reasoning"] == {"effort": "medium"}
    assert body["store"] is False and "reasoning.encrypted_content" in body["include"]
    key = body["prompt_cache_key"]
    assert len(key) == 32 and all(c in "0123456789abcdef" for c in key)
    fmt = body["text"]["format"]
    assert (fmt["type"], fmt["strict"], fmt["name"]) == ("json_schema", True, "Plan")
    assert "temperature" not in body


async def test_structured_reply_and_usage() -> None:
    wire = Wire(ok(response([text_message('{"intent": "look"}')], model="gpt-6.2-astra")))
    result = await wire.llm().structured(ASTRA, PROMPT, Plan)
    assert result.value == Plan(intent="look")
    assert result.billed == (ModelUsage("gpt-6.2-astra", LLMUsage(400, 50, 600, 0)),)


async def test_tool_loop_passes_output_back_and_errors_stay_outputs() -> None:
    async def find(arg: BaseModel) -> str:
        return "potion — Potion"

    tool = LookupTool(name="find_content", description="d", input_model=Find, run=find)
    first = response(
        [
            REASONING,
            call("c1", "find_content", '{"query": "pot"}'),
            call("c2", "nope", "{}"),
            call("c3", "find_content", '{"wrong": 1}'),
        ]
    )
    wire = Wire(ok(first), ok(response([text_message('{"intent": "buy"}')])))
    result = await wire.llm().structured(ASTRA, PROMPT, Plan, [tool])
    assert result.value.intent == "buy"
    first_body, second = wire.bodies
    assert first_body["tools"][0]["name"] == "find_content" and first_body["tools"][0]["strict"]
    kinds = [item.get("type", "message") for item in second["input"]]
    assert kinds[:2] == ["message", "reasoning"]  # the user turn, then round 1's output
    outputs = {
        i["call_id"]: i["output"]
        for i in second["input"]
        if i.get("type") == "function_call_output"
    }
    assert outputs["c1"] == "potion — Potion"
    assert outputs["c2"].startswith("no tool named") and "schema" in outputs["c3"]
    assert result.usage == LLMUsage(800, 100, 1200, 0)


async def test_round_cap() -> None:
    async def find(arg: BaseModel) -> str:
        return "again"

    tool = LookupTool(name="find_content", description="d", input_model=Find, run=find)
    loops = [ok(response([call(f"c{i}", "find_content", '{"query": "x"}')])) for i in range(5)]
    wire = Wire(*loops)
    with pytest.raises(LLMError, match="too long") as e:
        await wire.llm().structured(ASTRA, PROMPT, Plan, [tool])
    assert len(wire.bodies) == 4
    assert e.value.billed == (ModelUsage("gpt-6.2-astra", LLMUsage(1600, 200, 2400, 0)),)


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (
            response(
                [{**text_message(""), "content": [{"type": "refusal", "refusal": "I can't."}]}]
            ),
            LLMRefusalError,
        ),
        (
            response([text_message('{"int')], status="incomplete", reason="max_output_tokens"),
            LLMCutOffError,
        ),
        (response([], status="incomplete", reason="content_filter"), LLMRefusalError),
    ],
)
async def test_refusal_and_incomplete_are_typed(
    body: dict[str, Any], error: type[LLMError]
) -> None:
    with pytest.raises(error) as e:
        await Wire(ok(body)).llm().structured(ASTRA, PROMPT, Plan)
    assert type(e.value) is error
    assert e.value.billed == (ModelUsage("gpt-6.2-astra", LLMUsage(400, 50, 600, 0)),)


async def test_schema_mismatch_is_llm_error() -> None:
    with pytest.raises(LLMError, match="schema"):
        await (
            Wire(ok(response([text_message('{"other": 1}')]))).llm().structured(ASTRA, PROMPT, Plan)
        )


@pytest.mark.parametrize(
    ("status", "error"),
    [(429, LLMUnavailableError), (500, LLMUnavailableError), (400, LLMError), (401, LLMError)],
)
async def test_status_errors_map(status: int, error: type[LLMError]) -> None:
    reply = httpx2.Response(status, json={"error": {"message": "nope", "type": "x", "code": None}})
    with pytest.raises(error) as e:
        await Wire(reply).llm().structured(ASTRA, PROMPT, Plan)
    assert type(e.value) is error and KEY not in repr(e.value)


def sse(*events: dict[str, Any]) -> bytes:
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def delta(text: str, n: int) -> dict[str, Any]:
    return {
        "type": "response.output_text.delta",
        "delta": text,
        "item_id": "msg_1",
        "output_index": 0,
        "content_index": 0,
        "sequence_number": n,
        "logprobs": [],
    }


def streamed(body: bytes | httpx2.AsyncByteStream) -> httpx2.Response:
    headers = {"content-type": "text/event-stream"}
    if isinstance(body, bytes):
        return httpx2.Response(200, headers=headers, content=body)
    return httpx2.Response(200, headers=headers, stream=body)


async def test_stream_text_streams_deltas_and_reports_usage() -> None:
    done = {
        "type": "response.completed",
        "sequence_number": 3,
        "response": response([text_message("Rain falls.")]),
    }
    wire = Wire(streamed(sse(delta("Rain ", 1), delta("falls.", 2), done)))
    seen: list[str] = []

    async def on_text(t: str) -> None:
        seen.append(t)

    result = await wire.llm().stream_text(ASTRA, PROMPT, on_text)
    assert seen == ["Rain ", "falls."] and result.text == "Rain falls."
    assert result.usage == LLMUsage(400, 50, 600, 0) and wire.bodies[0]["stream"] is True


async def ignore(text: str) -> None:
    return None


async def test_stream_error_event_is_unavailable() -> None:
    error = {
        "type": "error",
        "code": "server_error",
        "message": "boom",
        "param": None,
        "sequence_number": 2,
    }
    with pytest.raises(LLMUnavailableError):
        await Wire(streamed(sse(delta("Rain ", 1), error))).llm().stream_text(ASTRA, PROMPT, ignore)


async def test_stream_connection_drop_is_unavailable() -> None:
    class Dropped(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield sse(delta("Rain ", 1))
            raise httpx2.RemoteProtocolError("peer closed connection")

    with pytest.raises(LLMUnavailableError):
        await Wire(streamed(Dropped())).llm().stream_text(ASTRA, PROMPT, ignore)


async def test_a_nested_stream_error_is_still_retryable() -> None:
    nested = {
        "type": "error",
        "error": {"type": "server_error", "code": "server_error", "message": "boom"},
    }
    body = b"event: error\ndata: " + json.dumps(nested).encode() + b"\n\n"
    with pytest.raises(LLMUnavailableError):
        await Wire(streamed(sse(delta("Rain ", 1)) + body)).llm().stream_text(ASTRA, PROMPT, ignore)


@pytest.mark.parametrize("code", ["bio_policy", "invalid_prompt"])
async def test_policy_failures_are_refusals(code: str) -> None:
    failed = response([], status="failed") | {"error": {"code": code, "message": "flagged"}}
    event = {"type": "response.failed", "sequence_number": 2, "response": failed}
    with pytest.raises(LLMRefusalError) as e:
        await Wire(streamed(sse(delta("Rain ", 1), event))).llm().stream_text(ASTRA, PROMPT, ignore)
    assert e.value.billed  # what the failed response reported
    flagged = httpx2.Response(
        400, json={"error": {"message": "x", "type": "invalid_request_error", "code": code}}
    )
    with pytest.raises(LLMRefusalError):
        await Wire(flagged).llm().structured(ASTRA, PROMPT, Plan)


async def test_an_exhausted_account_is_logged_and_not_retryable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    quota = httpx2.Response(
        429,
        json={
            "error": {
                "message": "quota",
                "type": "insufficient_quota",
                "code": "insufficient_quota",
            }
        },
    )
    with caplog.at_level("WARNING"), pytest.raises(LLMError) as e:
        await Wire(quota).llm().structured(ASTRA, PROMPT, Plan)
    assert type(e.value) is LLMError and not e.value.retryable
    assert "429" in caplog.text and "insufficient_quota" in caplog.text and KEY not in caplog.text
    with caplog.at_level("WARNING"), pytest.raises(LLMUnavailableError):
        await (
            Wire(
                httpx2.Response(
                    429,
                    json={"error": {"message": "slow", "type": "x", "code": "rate_limit_exceeded"}},
                )
            )
            .llm()
            .structured(ASTRA, PROMPT, Plan)
        )
    assert "rate_limit_exceeded" in caplog.text
