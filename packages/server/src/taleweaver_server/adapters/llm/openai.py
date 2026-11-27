"""OpenAI models through the Responses API, implementing the brain's `LLMClient` port.

What this relies on (checked against the installed `openai` SDK's types):
- Requests carry the system text as `instructions`, the chat as `input`, `reasoning.effort`
  and `max_output_tokens` (reasoning included). `store=False`: the provider keeps no copy
  of the game, so reasoning travels back in `input`, encrypted
  (`include=["reasoning.encrypted_content"]`).
- Structured replies use `text.format` (strict JSON schema); lookups are strict function
  tools whose results go back as `function_call_output` items.
- A refusal is a `refusal` content part; a cut-off is `status == "incomplete"`.
- `usage.input_tokens` includes the cached and cache-write tokens, so they are subtracted
  out of the plain input.
- Streaming is `create(stream=True)`: `response.output_text.delta` events, then
  `response.completed` / `response.incomplete`, or `error` / `response.failed`. Transport
  failures while streaming come out as `APIConnectionError`.
"""

import hashlib
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import openai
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

MAX_ROUNDS = 4
SERVER_ERROR = 500
CACHE_KEY_LENGTH = 32
RETRYABLE_CODES = frozenset({"server_error", "rate_limit_exceeded", "vector_store_timeout"})
POLICY_CODES = frozenset({"invalid_prompt", "bio_policy", "misalignment_policy_violation"})
EXHAUSTED_CODES = frozenset({"insufficient_quota"})  # retrying won't help: the account is out
_NAME = re.compile(r"[^A-Za-z0-9_-]")


def _schema_name(schema: type[BaseModel]) -> str:
    return _NAME.sub("_", schema.__name__)[:64] or "reply"


def _billed(response: Any) -> Billed:
    raw = response.usage
    if raw is None:
        return ()
    details = raw.input_tokens_details
    cached = getattr(details, "cached_tokens", 0) or 0
    written = getattr(details, "cache_write_tokens", 0) or 0
    usage = LLMUsage(
        input_tokens=max(0, (raw.input_tokens or 0) - cached - written),
        output_tokens=raw.output_tokens or 0,
        cache_read_tokens=cached,
        cache_write_tokens=written,
    )
    return (ModelUsage(response.model, usage),)


def _parts(response: Any) -> list[Any]:
    """The content parts of the reply's final messages (interim commentary left out)."""
    return [
        part
        for item in response.output
        if item.type == "message" and getattr(item, "phase", None) != "commentary"
        for part in item.content
    ]


def _check(response: Any) -> None:
    if any(part.type == "refusal" for part in _parts(response)):
        raise LLMRefusalError(None)
    status = response.status
    if status == "incomplete":
        details = response.incomplete_details
        reason = getattr(details, "reason", None) if details else None
        if reason == "max_output_tokens":
            raise LLMCutOffError()
        if reason == "content_filter":
            raise LLMRefusalError("content_filter")
        raise LLMError(f"incomplete: {reason}")
    if status != "completed":
        raise LLMError(f"unexpected status {status!r}")


def _text(response: Any) -> str:
    return "".join(part.text for part in _parts(response) if part.type == "output_text")


class OpenAILLM:
    provider = "openai"

    def __init__(self, client: openai.AsyncOpenAI) -> None:
        self._client = client

    @staticmethod
    def _request(call: ModelCall, prompt: Prompt) -> dict[str, Any]:
        instructions = "\n\n".join(block.text for block in prompt.system)
        cache_key = hashlib.sha256(instructions.encode()).hexdigest()[:CACHE_KEY_LENGTH]
        return {
            "model": call.model,
            "instructions": instructions,
            "input": [{"role": m.role, "content": m.text} for m in prompt.messages],
            "max_output_tokens": call.max_tokens,
            "reasoning": {"effort": call.effort},
            "store": False,
            "include": ["reasoning.encrypted_content"],
            "prompt_cache_key": cache_key,
        }

    async def _create(self, request: dict[str, Any]) -> Any:
        try:
            return await self._client.responses.create(**request)
        except openai.APIError as e:
            raise _translate(e) from None

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool] = (),
    ) -> Structured[T]:
        request = self._request(call, prompt)
        request["text"] = {
            "format": {
                "type": "json_schema",
                "name": _schema_name(schema),
                "schema": strict_json_schema(schema),
                "strict": True,
            }
        }
        by_name = {t.name: t for t in tools}
        if tools:
            request["tools"] = [
                {
                    "type": "function",
                    "name": t.name,
                    "description": t.description,
                    "parameters": strict_json_schema(t.input_model),
                    "strict": True,
                }
                for t in tools
            ]
        paid: list[ModelUsage] = []
        try:
            for _ in range(MAX_ROUNDS):
                response = await self._create(request)
                paid.extend(_billed(response))
                _check(response)
                calls = [item for item in response.output if item.type == "function_call"]
                if not calls:
                    return Structured(_parse(schema, response), merge_billed(paid), response.model)
                results = [await self._run_tool(by_name, item) for item in calls]
                request["input"] = [
                    *request["input"],
                    *(item.to_dict() for item in response.output),
                    *results,
                ]
            raise LLMError("the game master took too long to decide")
        except LLMError as e:
            e.billed = merge_billed(paid)
            raise

    async def _run_tool(self, by_name: dict[str, LookupTool], item: Any) -> dict[str, Any]:
        result: dict[str, Any] = {"type": "function_call_output", "call_id": item.call_id}
        tool = by_name.get(item.name)
        if tool is None:
            return result | {"output": f"no tool named {item.name}"}
        try:
            arg = tool.input_model.model_validate_json(item.arguments)
        except ValidationError:
            return result | {"output": "the input didn't match the tool's schema"}
        try:
            return result | {"output": await tool.run(arg)}
        except Exception:
            log.exception("lookup tool %s failed", tool.name)
            return result | {"output": "the lookup failed"}

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        request = self._request(call, prompt) | {"stream": True}
        final: Any = None
        try:
            stream = await self._client.responses.create(**request)
            async for event in stream:
                if event.type == "response.output_text.delta":
                    await on_text(event.delta)
                elif event.type in ("response.completed", "response.incomplete"):
                    final = event.response
                elif event.type == "response.failed":
                    raise _failed(event.response)
                elif event.type == "error":
                    raise _from_code(event.code, "stream error")
        except openai.APIError as e:
            raise _translate(e) from None
        if final is None:
            raise LLMUnavailableError("the stream ended without a response")
        billed = _billed(final)
        try:
            _check(final)
        except LLMError as e:
            e.billed = billed
            raise
        return Streamed(_text(final), billed, final.model)


def _parse[T: BaseModel](schema: type[T], response: Any) -> T:
    try:
        return schema.model_validate_json(_text(response))
    except ValidationError:
        raise LLMError("the structured reply didn't match its schema") from None


def _by_code(code: str | None) -> LLMError | None:
    """What an OpenAI error code alone says, if anything."""
    if code in POLICY_CODES:
        return LLMRefusalError(code)
    if code in EXHAUSTED_CODES:
        return LLMError(code)
    if code in RETRYABLE_CODES:
        return LLMUnavailableError(code)
    return None


def _from_code(code: str | None, detail: str) -> LLMError:
    log.warning("openai %s: code %s", detail, code)
    return _by_code(code) or LLMError(code or detail)


def _failed(response: Any) -> LLMError:
    error = _from_code(getattr(response.error, "code", None), "response failed")
    error.billed = _billed(response)
    return error


def _translate(error: openai.APIError) -> LLMError:
    """SDK errors become port errors; only the status, error code and request id are logged.

    The code decides first: a policy block is a refusal, an exhausted account isn't worth
    retrying, and a streamed `{"error": {...}}` (a bare APIError with no status) still maps
    by its code."""
    code = getattr(error, "code", None)
    if isinstance(error, openai.APIStatusError):
        log.warning(
            "openai request failed: status %s, code %s, request %s",
            error.status_code,
            code,
            getattr(error, "request_id", None),
        )
    decided = _by_code(code) if code not in RETRYABLE_CODES else None
    if decided is not None:
        return decided
    if isinstance(error, openai.APIConnectionError | openai.RateLimitError):
        return LLMUnavailableError(type(error).__name__)
    if isinstance(error, openai.APIStatusError):
        if error.status_code >= SERVER_ERROR:
            return LLMUnavailableError(f"status {error.status_code}")
        return LLMError(f"status {error.status_code}")
    return _by_code(code) or LLMError(type(error).__name__)
