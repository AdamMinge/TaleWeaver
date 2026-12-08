"""The local adapter driving the real `openai` SDK's Chat Completions over a mock HTTP
transport: request bodies, SSE parsing and error building are the SDK's own."""

import json
from typing import Any

import httpx2
import openai
import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.local import LocalLLM
from taleweaver_server.domain.llm import (
    ChatMessage,
    LLMCutOffError,
    LLMError,
    LLMUnavailableError,
    LLMUsage,
    LookupTool,
    ModelCall,
    ModelUsage,
    Prompt,
    SystemBlock,
)

QWEN = ModelCall(role="decide", model="local/qwen3:8b", effort="medium", max_tokens=4000)
PROMPT = Prompt(
    system=(SystemBlock("rules"), SystemBlock("setting", cache=True)),
    messages=(ChatMessage("user", "I look around."),),
)


class Plan(BaseModel):
    intent: str


class Find(BaseModel):
    query: str


def completion(
    content: str | None = '{"intent": "look"}',
    *,
    finish: str = "stop",
    tool_calls: list[dict[str, Any]] | None = None,
    use: dict[str, int] | None = None,
) -> httpx2.Response:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return httpx2.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": "qwen3:8b",
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": use or {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
        },
    )


def tool_call(id: str, name: str, args: str) -> dict[str, Any]:
    return {"id": id, "type": "function", "function": {"name": name, "arguments": args}}


class Wire:
    def __init__(self, *replies: httpx2.Response | Exception) -> None:
        self.replies = list(replies)
        self.requests: list[httpx2.Request] = []

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.content]

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def llm(self, reasoning_effort: str = "") -> LocalLLM:
        client = openai.AsyncOpenAI(
            api_key="local",
            base_url="http://ollama.test/v1",
            max_retries=0,
            http_client=openai.DefaultAsyncHttpx2Client(transport=httpx2.MockTransport(self)),
        )
        return LocalLLM(client, reasoning_effort=reasoning_effort)


async def test_request_shape() -> None:
    wire = Wire(completion())
    await wire.llm().structured(QWEN, PROMPT, Plan)
    (request,) = wire.requests
    assert request.url.path == "/v1/chat/completions"
    (body,) = wire.bodies
    assert body["model"] == "qwen3:8b"  # the prefix is ours, not the server's
    assert body["messages"] == [
        {"role": "system", "content": "rules\n\nsetting"},
        {"role": "user", "content": "I look around."},
    ]
    assert body["max_tokens"] == 4000
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["name"] == "Plan" and "intent" in json.dumps(fmt)
    assert "reasoning_effort" not in body and "tools" not in body
    sent = Wire(completion())
    await sent.llm(reasoning_effort="none").structured(QWEN, PROMPT, Plan)
    assert sent.bodies[0]["reasoning_effort"] == "none"


async def test_structured_reply_and_usage() -> None:
    result = await Wire(completion()).llm().structured(QWEN, PROMPT, Plan)
    assert result.value == Plan(intent="look") and result.model == "local/qwen3:8b"
    assert result.billed == (ModelUsage("local/qwen3:8b", LLMUsage(120, 30)),)


async def test_a_thought_and_a_code_fence_are_cleaned_off() -> None:
    content = '<think>hmm, a look</think>\n```json\n{"intent": "look"}\n```'
    result = await Wire(completion(content)).llm().structured(QWEN, PROMPT, Plan)
    assert result.value == Plan(intent="look")


async def test_a_mismatch_is_asked_again_once() -> None:
    wire = Wire(completion('{"nope": 1}'), completion())
    result = await wire.llm().structured(QWEN, PROMPT, Plan)
    assert result.value == Plan(intent="look")
    again = wire.bodies[1]["messages"]
    assert again[-2] == {"role": "assistant", "content": '{"nope": 1}'}
    assert again[-1]["role"] == "user" and "didn't match" in again[-1]["content"]
    assert result.usage == LLMUsage(240, 60)
    twice = Wire(completion('{"nope": 1}'), completion("not json at all"))
    with pytest.raises(LLMError) as e:
        await twice.llm().structured(QWEN, PROMPT, Plan)
    assert type(e.value) is LLMError and len(twice.requests) == 2
    assert e.value.billed == (ModelUsage("local/qwen3:8b", LLMUsage(240, 60)),)


async def test_tool_loop_passes_results_back() -> None:
    looked: list[str] = []

    async def find(arg: Find) -> str:
        looked.append(arg.query)
        return "potion — Potion"

    tool = LookupTool("find_content", "Find content ids by words.", Find, find)
    calls = [
        tool_call("c1", "find_content", '{"query": "potion"}'),
        tool_call("c2", "nowhere", "{}"),
    ]
    wire = Wire(completion(None, finish="tool_calls", tool_calls=calls), completion())
    result = await wire.llm().structured(QWEN, PROMPT, Plan, [tool])
    assert result.value == Plan(intent="look") and looked == ["potion"]
    first, second = wire.bodies
    assert first["tools"][0]["function"]["name"] == "find_content"
    messages = second["messages"]
    assert messages[-3]["role"] == "assistant" and messages[-3]["tool_calls"][0]["id"] == "c1"
    assert messages[-2] == {"role": "tool", "tool_call_id": "c1", "content": "potion — Potion"}
    assert messages[-1]["tool_call_id"] == "c2" and "no tool named" in messages[-1]["content"]


async def test_round_cap() -> None:
    forever = completion(
        None, finish="tool_calls", tool_calls=[tool_call("c1", "find_content", "{}")]
    )
    wire = Wire(forever)

    async def find(arg: Find) -> str:
        return "x"

    tool = LookupTool("find_content", "Find.", Find, find)
    with pytest.raises(LLMError):
        await wire.llm().structured(QWEN, PROMPT, Plan, [tool])
    assert len(wire.requests) == 4


async def test_cut_off() -> None:
    with pytest.raises(LLMCutOffError):
        await Wire(completion('{"inte', finish="length")).llm().structured(QWEN, PROMPT, Plan)


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (httpx2.Response(500, json={"error": {"message": "boom"}}), LLMUnavailableError),
        (httpx2.Response(503, json={"error": {"message": "busy"}}), LLMUnavailableError),
        (httpx2.Response(429, json={"error": {"message": "slow down"}}), LLMUnavailableError),
        (httpx2.Response(400, json={"error": {"message": "bad"}}), LLMError),
        (httpx2.ConnectError("refused"), LLMUnavailableError),
    ],
)
async def test_errors_map(reply: httpx2.Response | Exception, error: type[LLMError]) -> None:
    with pytest.raises(error) as e:
        await Wire(reply).llm().structured(QWEN, PROMPT, Plan)
    assert type(e.value) is error


async def test_a_model_the_server_lacks_is_named_and_not_retried() -> None:
    missing = httpx2.Response(404, json={"error": {"message": "model 'qwen3:8b' not found"}})
    with pytest.raises(LLMError) as e:
        await Wire(missing).llm().structured(QWEN, PROMPT, Plan)
    assert type(e.value) is LLMError and not e.value.retryable
    assert "qwen3:8b" in str(e.value)


def sse(*chunks: dict[str, Any]) -> bytes:
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks]
    return "".join([*lines, "data: [DONE]\n\n"]).encode()


def chunk(text: str | None = None, **delta: Any) -> dict[str, Any]:
    if text is not None:
        delta["content"] = text
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "qwen3:8b",
        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
    }


USAGE_CHUNK = {
    "id": "chatcmpl-1",
    "object": "chat.completion.chunk",
    "created": 0,
    "model": "qwen3:8b",
    "choices": [],
    "usage": {"prompt_tokens": 50, "completion_tokens": 2, "total_tokens": 52},
}


def streamed(body: bytes) -> httpx2.Response:
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=body)


class Seen:
    def __init__(self) -> None:
        self.parts: list[str] = []

    async def __call__(self, text: str) -> None:
        self.parts.append(text)


async def test_stream_text_streams_deltas_and_usage() -> None:
    wire = Wire(streamed(sse(chunk("Rain"), chunk(" falls"), USAGE_CHUNK)))
    seen = Seen()
    result = await wire.llm().stream_text(QWEN, PROMPT, seen)
    assert seen.parts == ["Rain", " falls"] and result.text == "Rain falls"
    assert result.usage == LLMUsage(50, 2) and result.model == "local/qwen3:8b"
    body = wire.bodies[0]
    assert body["stream"] is True and body["stream_options"] == {"include_usage": True}


async def test_stream_without_usage_counts_zero() -> None:
    result = await Wire(streamed(sse(chunk("Rain")))).llm().stream_text(QWEN, PROMPT, Seen())
    assert result.text == "Rain" and result.usage == LLMUsage(0, 0)


async def test_stream_drops_a_leading_thought_split_across_chunks() -> None:
    chunks = [
        chunk(reasoning="thinking out loud"),
        chunk("<thi"),
        chunk("nk>plan</th"),
        chunk("ink>Rain"),
        chunk(" falls"),
    ]
    seen = Seen()
    result = await Wire(streamed(sse(*chunks))).llm().stream_text(QWEN, PROMPT, seen)
    assert "".join(seen.parts) == "Rain falls" and result.text == "Rain falls"


async def test_a_stream_that_never_thinks_is_not_held_back_long() -> None:
    seen = Seen()
    await (
        Wire(streamed(sse(chunk("<b"), chunk("old> words")))).llm().stream_text(QWEN, PROMPT, seen)
    )
    assert "".join(seen.parts) == "<bold> words"


async def test_a_stream_cut_off_is_typed() -> None:
    cut = chunk("Rain")
    cut["choices"][0]["finish_reason"] = "length"
    with pytest.raises(LLMCutOffError):
        await Wire(streamed(sse(cut))).llm().stream_text(QWEN, PROMPT, Seen())


async def test_a_stream_that_cannot_connect_is_unavailable() -> None:
    with pytest.raises(LLMUnavailableError):
        await Wire(httpx2.ConnectError("refused")).llm().stream_text(QWEN, PROMPT, Seen())


async def test_models_lists_the_servers_models() -> None:
    listing = httpx2.Response(
        200,
        json={
            "object": "list",
            "data": [
                {"id": "qwen3:8b", "object": "model", "created": 0, "owned_by": "library"},
                {"id": "llama3.2", "object": "model", "created": 0, "owned_by": "library"},
            ],
        },
    )
    wire = Wire(listing)
    assert await wire.llm().models() == ["local/llama3.2", "local/qwen3:8b"]
    assert wire.requests[0].url.path == "/v1/models"
    with pytest.raises(LLMUnavailableError):
        await Wire(httpx2.ConnectError("refused")).llm().models()
