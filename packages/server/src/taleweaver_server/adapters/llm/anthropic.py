"""Claude through the Anthropic SDK, implementing the brain's `LLMClient` port.

What the current API requires (claude-api skill, cached 2026-11-03):
- Opus 5.5 always thinks: never send `thinking`; set `output_config.effort` explicitly
  (its default is `medium`).
- No forced `tool_choice` and no prefill: structured replies use
  `output_config.format` (json_schema), which works alongside lookup tools.
- Check `stop_reason` before reading content; `refusal` carries `stop_details.category`.
- Server-side fallbacks are on by default for the models that support them.
- Billing: `usage.iterations` is the per-attempt truth (a declined attempt and the fallback
  that served the reply are separate entries, each with its own model); top-level `usage`
  covers only the attempt that produced the message.
- Mid-stream failures arrive as an `error` SSE event (an `APIStatusError` with the stream's
  200 status, the real cause in `body.error.type`) or as a raw httpx2 transport error.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import anthropic
import httpx2
from pydantic import BaseModel, ValidationError

from taleweaver_server.application.schema import strict_json_schema
from taleweaver_server.domain.llm import (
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
    merge_billed,
)

log = logging.getLogger(__name__)

FALLBACK_MODELS = frozenset({"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"})
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_ROUNDS = 4
SERVER_ERROR = 500
RETRYABLE_TYPES = frozenset({"overloaded_error", "api_error", "rate_limit_error"})


def _usage(raw: Any) -> LLMUsage:
    return LLMUsage(
        input_tokens=raw.input_tokens or 0,
        output_tokens=raw.output_tokens or 0,
        cache_read_tokens=getattr(raw, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(raw, "cache_creation_input_tokens", 0) or 0,
    )


def _billed(message: Any, requested: str) -> Billed:
    """What this response was charged for, by model (see the module notes)."""
    iterations = getattr(message.usage, "iterations", None)
    if not iterations:
        return (ModelUsage(message.model, _usage(message.usage)),)
    return merge_billed(
        [ModelUsage(getattr(it, "model", None) or requested, _usage(it)) for it in iterations]
    )


def _seen_so_far(stream: Any, requested: str) -> Billed:
    try:
        snapshot = stream.current_message_snapshot  # asserts once message_start has arrived
    except AssertionError:
        return ()
    return _billed(snapshot, requested) if snapshot is not None else ()


def _check_stop(message: Any) -> None:
    stop = message.stop_reason
    if stop == "refusal":
        details = getattr(message, "stop_details", None)
        raise LLMRefusalError(getattr(details, "category", None) if details else None)
    if stop == "max_tokens":
        raise LLMCutOffError()
    if stop not in ("end_turn", "tool_use", "stop_sequence"):
        raise LLMError(f"unexpected stop reason {stop!r}")


def _text(message: Any) -> str:
    return "".join(block.text for block in message.content if block.type == "text")


class AnthropicLLM:
    provider = "anthropic"

    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        *,
        fallback_models: frozenset[str] = FALLBACK_MODELS,
    ) -> None:
        self._client = client
        self._fallback_models = fallback_models

    def _request(self, call: ModelCall, prompt: Prompt) -> dict[str, Any]:
        last_cached = max((i for i, b in enumerate(prompt.system) if b.cache), default=-1)
        system = [
            {"type": "text", "text": b.text}
            | ({"cache_control": {"type": "ephemeral"}} if i == last_cached else {})
            for i, b in enumerate(prompt.system)
        ]
        request: dict[str, Any] = {
            "model": call.model,
            "max_tokens": call.max_tokens,
            "system": system,
            "messages": [{"role": m.role, "content": m.text} for m in prompt.messages],
            "output_config": {"effort": call.effort},
        }
        if call.model in self._fallback_models:
            request["betas"] = [FALLBACK_BETA]
            request["fallbacks"] = "default"
        return request

    async def _create(self, request: dict[str, Any]) -> Any:
        try:
            return await self._client.beta.messages.create(**request)
        except anthropic.APIError as e:
            raise _translate(e) from None

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool] = (),
    ) -> Structured[T]:
        request = self._request(call, prompt)
        request["output_config"]["format"] = {
            "type": "json_schema",
            "schema": strict_json_schema(schema),
        }
        by_name = {t.name: t for t in tools}
        if tools:
            request["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": strict_json_schema(t.input_model),
                    "strict": True,
                }
                for t in tools
            ]
        paid: list[ModelUsage] = []  # every round so far: a failure still owes for them
        try:
            for _ in range(MAX_ROUNDS):
                message = await self._create(request)
                paid.extend(_billed(message, call.model))
                _check_stop(message)
                if message.stop_reason != "tool_use":
                    return Structured(_parse(schema, message), merge_billed(paid), message.model)
                results = [
                    await self._run_tool(by_name, block)
                    for block in message.content
                    if block.type == "tool_use"
                ]
                request["messages"] = [
                    *request["messages"],
                    {"role": "assistant", "content": message.content},
                    {"role": "user", "content": results},
                ]
            raise LLMError("the game master took too long to decide")
        except LLMError as e:
            e.billed = merge_billed(paid)
            raise

    async def _run_tool(self, by_name: dict[str, LookupTool], block: Any) -> dict[str, Any]:
        result: dict[str, Any] = {"type": "tool_result", "tool_use_id": block.id}
        tool = by_name.get(block.name)
        if tool is None:
            return result | {"content": f"no tool named {block.name}", "is_error": True}
        try:
            arg = tool.input_model.model_validate(block.input)
        except ValidationError:
            return result | {
                "content": "the input didn't match the tool's schema",
                "is_error": True,
            }
        try:
            return result | {"content": await tool.run(arg)}
        except Exception:
            log.exception("lookup tool %s failed", tool.name)
            return result | {"content": "the lookup failed", "is_error": True}

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        request = self._request(call, prompt)
        seen: Billed = ()  # what a stream that fails part-way had reported so far
        try:
            async with self._client.beta.messages.stream(**request) as stream:
                try:
                    async for chunk in stream.text_stream:
                        await on_text(chunk)
                    message = await stream.get_final_message()
                except (anthropic.APIError, httpx2.TransportError):
                    seen = _seen_so_far(stream, call.model)
                    raise
        except anthropic.APIError as e:
            error = _translate(e)
            error.billed = seen
            raise error from None
        except httpx2.TransportError as e:
            log.warning("anthropic stream broke: %s", type(e).__name__)
            error = LLMUnavailableError(type(e).__name__)
            error.billed = seen
            raise error from None
        billed = _billed(message, call.model)
        try:
            _check_stop(message)
        except LLMError as e:
            e.billed = billed
            raise
        return Streamed(_text(message), billed, message.model)


def _parse[T: BaseModel](schema: type[T], message: Any) -> T:
    try:
        return schema.model_validate_json(_text(message))
    except ValidationError:
        raise LLMError("the structured reply didn't match its schema") from None


def _error_type(error: anthropic.APIError) -> str | None:
    body = error.body
    inner = body.get("error") if isinstance(body, dict) else None
    kind = inner.get("type") if isinstance(inner, dict) else None
    return kind if isinstance(kind, str) else None


def _translate(error: anthropic.APIError) -> LLMError:
    """SDK errors become port errors; only the status, error type and request id are logged.

    The error type decides as well as the status: a mid-stream `overloaded_error` comes with
    the stream's 200 status."""
    if isinstance(error, anthropic.APIConnectionError | anthropic.RateLimitError):
        return LLMUnavailableError(type(error).__name__)
    kind = _error_type(error)
    if isinstance(error, anthropic.APIStatusError):
        log.warning(
            "anthropic request failed: status %s, type %s, request %s",
            error.status_code,
            kind,
            getattr(error, "request_id", None),
        )
        detail = f"status {error.status_code}" + (f" ({kind})" if kind else "")
        if error.status_code >= SERVER_ERROR or kind in RETRYABLE_TYPES:
            return LLMUnavailableError(detail)
        return LLMError(detail)
    if kind in RETRYABLE_TYPES:
        return LLMUnavailableError(kind)
    return LLMError(type(error).__name__)
