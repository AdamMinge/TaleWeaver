"""Claude through the Anthropic SDK, implementing the brain's `LLMClient` port.

What the current API requires (claude-api skill, cached 2026-11-03):
- Opus 5.5 always thinks: never send `thinking`; set `output_config.effort` explicitly
  (its default is `medium`).
- No forced `tool_choice` and no prefill: structured replies use
  `output_config.format` (json_schema), which works alongside lookup tools.
- Check `stop_reason` before reading content; `refusal` carries `stop_details.category`.
- Server-side fallbacks are on by default for the models that support them.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError

from taleweaver_server.application.schema import strict_json_schema
from taleweaver_server.domain.llm import (
    ZERO_USAGE,
    LLMCutOffError,
    LLMError,
    LLMRefusalError,
    LLMUnavailableError,
    LLMUsage,
    LookupTool,
    ModelCall,
    Prompt,
    Streamed,
    Structured,
)

log = logging.getLogger(__name__)

FALLBACK_MODELS = frozenset({"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"})
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_ROUNDS = 4
SERVER_ERROR = 500


def _usage(raw: Any) -> LLMUsage:
    return LLMUsage(
        input_tokens=raw.input_tokens or 0,
        output_tokens=raw.output_tokens or 0,
        cache_read_tokens=getattr(raw, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(raw, "cache_creation_input_tokens", 0) or 0,
    )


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
        usage = ZERO_USAGE
        for _ in range(MAX_ROUNDS):
            message = await self._create(request)
            usage = usage + _usage(message.usage)
            _check_stop(message)
            if message.stop_reason != "tool_use":
                try:
                    value = schema.model_validate_json(_text(message))
                except ValidationError:
                    raise LLMError("the structured reply didn't match its schema") from None
                return Structured(value, usage, message.model)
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
        try:
            async with self._client.beta.messages.stream(**request) as stream:
                async for chunk in stream.text_stream:
                    await on_text(chunk)
                message = await stream.get_final_message()
        except anthropic.APIError as e:
            raise _translate(e) from None
        _check_stop(message)
        return Streamed(_text(message), _usage(message.usage), message.model)


def _translate(error: anthropic.APIError) -> LLMError:
    """SDK errors become port errors; only the status and request id are logged."""
    if isinstance(error, anthropic.APIConnectionError | anthropic.RateLimitError):
        return LLMUnavailableError(type(error).__name__)
    if isinstance(error, anthropic.APIStatusError):
        log.warning(
            "anthropic request failed: status %s, request %s",
            error.status_code,
            getattr(error, "request_id", None),
        )
        if error.status_code >= SERVER_ERROR:
            return LLMUnavailableError(f"status {error.status_code}")
        return LLMError(f"status {error.status_code}")
    return LLMError(type(error).__name__)
