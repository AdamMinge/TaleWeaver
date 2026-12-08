"""Models on a server of your own (Ollama, llama.cpp, vLLM, LM Studio) through the
OpenAI-compatible Chat Completions API, implementing the brain's `LLMClient` port.

What this relies on, and why it differs from the OpenAI adapter:
- Local servers speak Chat Completions, not the Responses API: the system blocks become one
  `system` message, lookups are `tools` whose results go back as `tool` messages, and a
  structured reply asks for `response_format` (a strict JSON schema).
- Our names carry a `local/` prefix (so a game can pick between providers); the server
  knows the model by the rest of it. Usage is billed under our name, and costs nothing.
- Small models don't always keep to the schema: a leading `<think>…</think>` and a code
  fence are cleaned off, and a reply that still doesn't match is asked for once more.
- Streaming drops a leading thought too, even when its tags are split across chunks; a
  separate `reasoning` field (Ollama's thinking) is never shown.
- A server that can't be reached, or is busy, is retryable; a model it doesn't have is not.
"""

import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import openai
from pydantic import BaseModel

from taleweaver_server.adapters.llm.lookups import parse_reply, run_lookup
from taleweaver_server.application.schema import strict_json_schema
from taleweaver_server.domain.llm import (
    LOCAL_PREFIX,
    Billed,
    LLMCutOffError,
    LLMError,
    LLMRefusalError,
    LLMUnavailableError,
    LLMUsage,
    LookupTool,
    ModelCall,
    ModelUsage,
    Prompt,
    Streamed,
    Structured,
    local_name,
    merge_billed,
)

log = logging.getLogger(__name__)

MAX_ROUNDS = 4
SERVER_ERROR = 500
NOT_FOUND = 404
THINK_OPEN = "<think>"
THINK_CLOSE = "</think>"
_THOUGHT = re.compile(r"^\s*<think>.*?</think>\s*", re.S)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")
_NAME = re.compile(r"[^A-Za-z0-9_-]")
ASK_AGAIN = (
    "That reply didn't match the required JSON schema. "
    "Reply again with only the JSON object, nothing else."
)


def _clean(text: str) -> str:
    """The reply without a leading thought or a code fence around it."""
    return _FENCE.sub("", _THOUGHT.sub("", text).strip())


def _usage(raw: Any) -> LLMUsage:
    if raw is None:
        return LLMUsage(0, 0)
    return LLMUsage(raw.prompt_tokens or 0, raw.completion_tokens or 0)


class _ThoughtFilter:
    """Passes streamed text through, minus a leading `<think>…</think>`.

    Text is held back only while it could still be the start of a thought; anything else
    flows straight on."""

    def __init__(self) -> None:
        self._state = "start"
        self._held = ""

    def feed(self, text: str) -> str:
        self._held += text
        if self._state == "start":
            head = self._held.lstrip()
            if head.startswith(THINK_OPEN):
                self._state, self._held = "thinking", head[len(THINK_OPEN) :]
            elif THINK_OPEN.startswith(head):
                return ""  # still maybe a thought
            else:
                self._state = "open"
        if self._state == "thinking":
            end = self._held.find(THINK_CLOSE)
            if end < 0:
                self._held = self._held[-len(THINK_CLOSE) :]
                return ""
            self._state, self._held = "after", self._held[end + len(THINK_CLOSE) :]
        if self._state == "after":
            self._held = self._held.lstrip()
            if not self._held:
                return ""
            self._state = "open"
        out, self._held = self._held, ""
        return out

    def flush(self) -> str:
        """What was held back when the stream ended: a lone `<thi` is just text."""
        out = self._held if self._state in ("start", "open") else ""
        self._held = ""
        return out


class LocalLLM:
    provider = "local"

    def __init__(self, client: openai.AsyncOpenAI, *, reasoning_effort: str = "") -> None:
        self._client = client
        self._reasoning_effort = reasoning_effort

    async def models(self) -> list[str]:
        """The server's models, under our names, sorted."""
        try:
            page = await self._client.models.list()
        except openai.APIError as e:
            raise _translate(e, "") from None
        return sorted(f"{LOCAL_PREFIX}{m.id}" for m in page.data)

    def _request(self, call: ModelCall, prompt: Prompt) -> dict[str, Any]:
        system = "\n\n".join(block.text for block in prompt.system)
        request: dict[str, Any] = {
            "model": local_name(call.model),
            "messages": [
                {"role": "system", "content": system},
                *({"role": m.role, "content": m.text} for m in prompt.messages),
            ],
            "max_tokens": call.max_tokens,
        }
        if self._reasoning_effort:
            request["reasoning_effort"] = self._reasoning_effort
        return request

    async def _create(self, request: dict[str, Any]) -> Any:
        try:
            return await self._client.chat.completions.create(**request)
        except openai.APIError as e:
            raise _translate(e, request["model"]) from None

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool[Any]] = (),
    ) -> Structured[T]:
        request = self._request(call, prompt)
        request["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": _NAME.sub("_", schema.__name__)[:64] or "reply",
                "schema": strict_json_schema(schema),
                "strict": True,
            },
        }
        by_name = {t.name: t for t in tools}
        if tools:
            request["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": strict_json_schema(t.input_model),
                        "strict": True,
                    },
                }
                for t in tools
            ]
        paid: list[ModelUsage] = []
        asked_again = False
        try:
            for _ in range(MAX_ROUNDS):
                response = await self._create(request)
                paid.append(ModelUsage(call.model, _usage(response.usage)))
                choice = response.choices[0]
                message = choice.message
                if getattr(message, "refusal", None):
                    raise LLMRefusalError(None)
                if choice.finish_reason == "length":
                    raise LLMCutOffError()
                if message.tool_calls:
                    request["messages"] = [
                        *request["messages"],
                        _assistant_calls(message),
                        *[await _run_tool(by_name, item) for item in message.tool_calls],
                    ]
                    continue
                content = message.content or ""
                try:
                    value = parse_reply(schema, _clean(content))
                except LLMError:
                    if asked_again:
                        raise
                    asked_again = True
                    request["messages"] = [
                        *request["messages"],
                        {"role": "assistant", "content": content},
                        {"role": "user", "content": ASK_AGAIN},
                    ]
                    continue
                return Structured(value, merge_billed(paid), call.model)
            raise LLMError("the game master took too long to decide")
        except LLMError as e:
            e.billed = merge_billed(paid)
            raise

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        request = self._request(call, prompt) | {
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        thoughts = _ThoughtFilter()
        parts: list[str] = []
        usage = LLMUsage(0, 0)
        finish: str | None = None

        async def emit(text: str) -> None:
            if text:
                parts.append(text)
                await on_text(text)

        try:
            stream = await self._client.chat.completions.create(**request)
            async for chunk in stream:
                if chunk.usage is not None:
                    usage = _usage(chunk.usage)
                for choice in chunk.choices:
                    if choice.delta.content:
                        await emit(thoughts.feed(choice.delta.content))
                    finish = choice.finish_reason or finish
        except openai.APIError as e:
            raise _translate(e, request["model"]) from None
        await emit(thoughts.flush())
        billed: Billed = (ModelUsage(call.model, usage),)
        if finish == "length":
            cut = LLMCutOffError()
            cut.billed = billed
            raise cut
        return Streamed("".join(parts), billed, call.model)


def _assistant_calls(message: Any) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": message.content or "",
        "tool_calls": [
            {
                "id": item.id,
                "type": "function",
                "function": {"name": item.function.name, "arguments": item.function.arguments},
            }
            for item in message.tool_calls
        ],
    }


async def _run_tool(by_name: dict[str, LookupTool[Any]], item: Any) -> dict[str, Any]:
    outcome = await run_lookup(by_name, item.function.name, item.function.arguments or "{}")
    return {"role": "tool", "tool_call_id": item.id, "content": outcome.text}


def _translate(error: openai.APIError, model: str) -> LLMError:
    """SDK errors become port errors; only the status is logged."""
    if isinstance(error, openai.APIConnectionError | openai.RateLimitError):
        return LLMUnavailableError(type(error).__name__)
    if isinstance(error, openai.APIStatusError):
        status = error.status_code
        log.warning("local model request failed: status %s", status)
        if status >= SERVER_ERROR:
            return LLMUnavailableError(f"status {status}")
        if status == NOT_FOUND:
            return LLMError(f"the local server has no model {model}")
        return LLMError(f"status {status}")
    return LLMError(type(error).__name__)
