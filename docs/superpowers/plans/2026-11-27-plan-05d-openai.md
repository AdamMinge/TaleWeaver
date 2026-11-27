# Plan 5d: OpenAI as the Game Master — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A server can run its game master on OpenAI models instead of Claude.
- `TALEWEAVER_LLM_PROVIDER=openai` with `TALEWEAVER_OPENAI_API_KEY` uses `gpt-6.2-astra`
  for the main roles and `gpt-6-luna` for the cheap ones.
- Every 5a guarantee holds: strict structured replies with read-only lookup tools, streamed
  narration, typed errors, and metered usage priced in dollars.

**Architecture:**
- `adapters/llm/openai.py` implements the existing `LLMClient` port over the OpenAI Python
  SDK's **Responses API**. Nothing else changes shape.
- `strict_json_schema` gets one provider-neutral tweak: `const` becomes a one-value `enum`.
- The composition root picks the adapter and each provider's default models.

**Tech Stack:** `openai` Python SDK 3.x (`AsyncOpenAI`, `client.responses.create`). It is
built on httpx2, like the Anthropic SDK, so the wire tests use `httpx2.MockTransport`.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §3 (Anthropic or OpenAI)
- §5 (official models)
- §8.4 (the `LLMClient` port, metering)
- §14 (opt-in live tests)

**OpenAI facts this plan relies on** (developers.openai.com, read 2026-11-27). Some come
from summaries rather than verbatim text, so **verify each against the installed SDK's
types before relying on it**, and record any difference as a ruling:
- **Models and prices** per 1M tokens, standard tier, input up to 272K:

  | Model | Input | Output | Cached input |
  |---|---|---|---|
  | `gpt-6.2-astra` (flagship) | $8.00 | $40.00 | $0.40 |
  | `gpt-6-luna` (cheap) | $0.10 | $0.50 | $0.01 |

  Both have a 1.05M-token context and 128K max output. Reasoning effort: Astra accepts
  `low`…`max`; Luna accepts `none`…`max`.
- **`client.responses.create(...)` parameters:**
  - `model`, `instructions` (the system text) and `input` (a list of
    `{"role": ..., "content": ...}`)
  - `max_output_tokens`, which includes reasoning tokens
  - `reasoning={"effort": ...}`
  - `text={"format": {"type": "json_schema", "name": <a-zA-Z0-9_-, at most 64>, "schema": ..., "strict": True}}`
  - `tools=[{"type": "function", "name", "description", "parameters", "strict": True}]`
  - `store` (default true), `prompt_cache_key`, `stream`
- **The response:**
  - `output` items: `message`, whose content parts are `output_text` (`.text`) or
    `refusal` (`.refusal`); `function_call` (`call_id`, `name`, `arguments` as a JSON
    string); and `reasoning`.
  - `status` (`completed` / `incomplete` / …), with `incomplete_details.reason`
    (`max_output_tokens`, `content_filter`, …).
  - `model`.
  - `usage`: `input_tokens` (includes cached), `output_tokens` (includes reasoning),
    `input_tokens_details.cached_tokens`.
- **Tool results go back as input items**
  `{"type": "function_call_output", "call_id": ..., "output": "<string>"}`. Reasoning items
  from the response must be passed back with them; the guide does `input += response.output`.
- **Streaming:** `await client.responses.create(..., stream=True)`, then `async for event`.
  The events are `response.output_text.delta` (`event.delta`), `response.completed` /
  `response.incomplete` (`event.response`), `response.failed` and `error`.
- **Errors:**
  - All inherit `openai.APIError`.
  - `APIConnectionError` (including `APITimeoutError`) when no response arrives.
  - `APIStatusError` (with `status_code`) and its subclasses: `RateLimitError` (429),
    `InternalServerError` (≥500), `BadRequestError` and others.
  - Stream-consumption transport failures also raise `APIConnectionError`.
  - The SDK retries connection errors, 408, 409, 429 and ≥500 twice by default.
- **Strict schema rules:**
  - The root must be an object, not `anyOf`. Every property is required, and
    `additionalProperties: false`.
  - `anyOf` inside properties and `$defs`/`$ref` are supported.
  - Not supported: `allOf`, `not`, `if`/`then`/`else`.
  - Limits: 5000 properties, 10 levels of nesting, 1000 enum values, and 120,000 characters
    of names and enum or const values.

## Global Constraints

- **Confinement and layers:**
  - Only `taleweaver_server.adapters.llm.openai` and `taleweaver_server.entrypoints.wiring`
    import `openai`. Add `wiring` to the existing `tests/confinement.py` row, as was done for
    `anthropic`.
  - Layers are unchanged.
- **Privacy:** `store=False` on every request, so the provider keeps no copy of the game.
  Reasoning is passed back statelessly. Request `include=["reasoning.encrypted_content"]`
  if the installed SDK's types show it's needed for that.
- **Secrets:** the API key comes only from settings (`SecretStr`). It never appears in logs,
  errors, usage rows or fixtures. Wire tests use the literal `"test-key-not-real"`.
- **Port semantics, as 5a defined them:**
  - Port errors carry what the failed call was billed (`LLMError.billed`).
  - `retryable` is true only for unavailability.
  - Lookup-tool failures go back to the model as tool output: `"the lookup failed"` /
    `"the input didn't match the tool's schema"`. They are never raised.
  - The tool loop is capped at 4 rounds.
- **Usage:** OpenAI's `input_tokens` includes the cached ones. Record
  `input_tokens - cached_tokens` as input and `cached_tokens` as `cache_read_tokens`; cache
  writes are 0. Never double-count.
- **Tests:** no test calls OpenAI unless opted in with `TALEWEAVER_LIVE_OPENAI=1` (the
  `live` marker), with the key exported in the owner's own shell.
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **A failure mid-stream.** An `error` event, `response.failed`, or a dropped connection
   after some text was shown becomes `LLMUnavailableError` for a server-side or rate-limit
   failure and `LLMError` otherwise. It carries any usage known so far. The turn rolls back,
   as in 5b.
2. **Refusals and cut-offs.**
   - A `refusal` content part becomes `LLMRefusalError`, as does `incomplete` with reason
     `content_filter`.
   - `incomplete` with reason `max_output_tokens` becomes `LLMCutOffError`.
   - Each carries its billed usage, and none is half-parsed as JSON.
3. **A tool loop without stored state.** With `store=False`, round 2 still works because the
   previous output items (reasoning included) go back in `input`. An unknown tool, bad
   arguments or a tool that raises reaches the model as an error output. More than 4 rounds
   is an `LLMError`.
4. **Usage and prices.** Cached input isn't counted twice, reasoning tokens are billed as
   output, and an unknown OpenAI model is charged at the dearest known rate, as in 5a.
5. **Configuration.**
   - Provider `openai` without a key leaves the GM off, with a log line naming the setting.
   - Claude model ids are never sent to OpenAI: each provider has its own default models
     unless `main_model` / `cheap_model` are set.

---

### Task 1: The OpenAI adapter

**Files:**
- Create: `packages/server/src/taleweaver_server/adapters/llm/openai.py`
- Modify: `packages/server/src/taleweaver_server/application/schema.py` (`const` → `enum`)
- Modify: `packages/server/pyproject.toml` (`openai>=3.60`), `tests/confinement.py`
- Test: `packages/server/tests/test_openai_wire.py`, `test_llm_port.py`

**Interfaces:**
- Produces `OpenAILLM(client: openai.AsyncOpenAI)`, with `provider = "openai"`, implementing
  `structured` and `stream_text` exactly as the port defines them.
- **The request** (one helper, shared by both calls):
  - `model=call.model`
  - `instructions = "\n\n".join(b.text for b in prompt.system)`
  - `input=[{"role": m.role, "content": m.text} for m in prompt.messages]`
  - `max_output_tokens=call.max_tokens`
  - `reasoning={"effort": call.effort}`
  - `store=False`
  - `prompt_cache_key = sha256(instructions)[:32]`, so requests with the same system text
    share a cache and nothing identifying is sent
- **`structured`** adds:
  - `text={"format": {"type": "json_schema", "name": _schema_name(schema), "schema": strict_json_schema(schema), "strict": True}}`
    - `_schema_name` keeps `[A-Za-z0-9_-]` and cuts at 64 characters
  - `tools` as strict functions when given
  - **The loop:** while the response has `function_call` items, run each tool, as the
    Anthropic adapter's `_run_tool` does but with string output, then append
    `response.output` plus one `function_call_output` per call to `input` and ask again.
    The loop runs at most `MAX_ROUNDS = 4` times.
  - **The text:** the concatenated `output_text` parts of the final message, validated with
    `schema.model_validate_json`. A mismatch is
    `LLMError("the structured reply didn't match its schema")`.
- **Stop checks**, before any text is read:
  - a `refusal` part → `LLMRefusalError(None)`
  - `status == "incomplete"`:
    - reason `max_output_tokens` → `LLMCutOffError`
    - reason `content_filter` → `LLMRefusalError("content_filter")`
    - otherwise `LLMError("incomplete: <reason>")`
  - `status` not in `("completed", "incomplete")` → `LLMError(f"unexpected status {status!r}")`
- **`stream_text`:**
  - `await client.responses.create(..., stream=True)`, then `async for event`.
  - `response.output_text.delta` → `on_text(event.delta)`
  - `response.completed` / `response.incomplete` give the final response, which gets the
    stop checks
  - `error` and `response.failed` → the translated error
  - The result is `Streamed(text, billed, model)`.
- **Usage:**
  - `_billed(response) -> Billed`:
    `ModelUsage(response.model, LLMUsage(input_tokens - cached, output_tokens, cached, 0))`.
  - Every round's usage is summed with `merge_billed`. On any failure the usage so far is
    attached to `e.billed`, as in 5a.
- **`_translate(error)`:**
  - `APIConnectionError` and `RateLimitError` → `LLMUnavailableError(type name)`
  - `APIStatusError` with status ≥ 500 → `LLMUnavailableError(f"status {code}")`
  - other `APIStatusError` → `LLMError(f"status {code}")`
  - anything else → `LLMError(type name)`

  It logs only the status and request id. Stream `error` events map by their `code`:
  `server_error`, `rate_limit_exceeded` and `overloaded` (or what the SDK's type lists) →
  unavailable; others → `LLMError`.
- **In `schema.py`:** a node with `const` is emitted as `{"enum": [value]}` (plus title and
  description). `test_llm_port` asserts that no `const` remains and that Anthropic-side tests
  still pass. Both providers accept one-value enums; OpenAI's docs don't promise `const`.

- [ ] **Step 1: Write the failing tests.**

  In `test_openai_wire.py`, the real SDK is driven over `httpx2.MockTransport`:
  `openai.AsyncOpenAI(api_key="test-key-not-real", base_url="http://wire.test/v1", max_retries=0, http_client=openai.DefaultAsyncHttpx2Client(transport=...))`.
  Verify the class name in the installed SDK.
  - `test_request_shape`:
    - The JSON body has the model, `instructions` (system texts joined), `input`,
      `max_output_tokens`, `reasoning.effort`, and `store: false`.
    - It has a `prompt_cache_key` of 32 hex characters.
    - `text.format` has `type: json_schema`, `strict: true` and a sanitized name.
    - It has no `temperature`.
  - `test_structured_reply_and_usage`:
    - Usage `input_tokens=1000`, `cached_tokens=600` and `output_tokens=50` gives
      `LLMUsage(400, 50, 600, 0)`, billed to the response's model.
  - `test_tool_loop_passes_output_back_and_errors_stay_outputs`:
    - Round 1 returns a `reasoning` item and three `function_call`s: good, unknown tool, and
      bad arguments.
    - Round 2's request `input` contains the round-1 output items (reasoning included) and
      three `function_call_output`s, two saying `"the …"` errors.
    - Round 2 returns the JSON message. The usage is the sum of both rounds.
  - `test_round_cap`: five tool-call rounds give an `LLMError` after 4 requests, with
    `billed` summing them.
  - `test_refusal_and_incomplete_are_typed` (parametrized):
    - a refusal part → `LLMRefusalError`
    - `incomplete` with `max_output_tokens` → `LLMCutOffError`
    - `incomplete` with `content_filter` → `LLMRefusalError`

    Each carries `billed`.
  - `test_schema_mismatch_is_llm_error`
  - `test_status_errors_map` (parametrized): 429 → unavailable, 500 → unavailable,
    400 → `LLMError`, 401 → `LLMError`, whose text doesn't contain the key.
  - `test_stream_text_streams_deltas_and_reports_usage`: an SSE body with two
    `response.output_text.delta` events and a `response.completed`.
  - `test_stream_error_event_is_unavailable`: an `error` event with a server-error code
    after one delta.
  - `test_stream_connection_drop_is_unavailable`: the byte stream raises
    `httpx2.RemoteProtocolError` after one delta.

  In `test_llm_port.py`:
  - `test_strict_schema_writes_const_as_a_one_value_enum`.

- [ ] **Step 2: Run them** → FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement.** First check the installed SDK's types for:
  - event classes and type strings
  - `Response.usage` field names
  - `incomplete_details`
  - whether `reasoning` items need `include=["reasoning.encrypted_content"]` with
    `store=False`
  - the `DefaultAsyncHttpx2Client` name

  Ledger each difference from the facts above.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(brain): the OpenAI adapter over the Responses API"`

---

### Task 2: Choosing the provider, prices, and the live check

**Files:**
- Modify: `packages/server/src/taleweaver_server/config.py`:
  - `llm_provider: Literal["anthropic", "openai", "none"]`
  - `main_model: str = ""` and `cheap_model: str = ""`, where empty means the provider's
    default
- Modify: `packages/server/src/taleweaver_server/entrypoints/wiring.py`:
  - `DEFAULT_MODELS = {"anthropic": ("claude-opus-5-5", "claude-haiku-5-5"), "openai": ("gpt-6.2-astra", "gpt-6-luna")}`
  - `models_for(settings) -> tuple[str, str]`
  - `build_llm` handles `openai`
- Modify: `packages/server/src/taleweaver_server/application/metering.py` (`PRICES`)
- Modify: `.env.example`, `CLAUDE.md` (the OpenAI live-test line)
- Test: `packages/server/tests/test_wiring.py`, `test_metering.py`, `test_live_openai.py`

**Interfaces:**
- `models_for(settings)` returns `(settings.main_model or default_main, settings.cheap_model or default_cheap)`
  for the chosen provider. Provider `none` uses the Anthropic defaults, which go unused.
- `build_llm(settings) -> LLMClient | None`:
  - for `openai` with a non-empty `openai_api_key`:
    `OpenAILLM(openai.AsyncOpenAI(api_key=...))`
  - for `openai` without one: `None`, logging
    `"GM disabled: TALEWEAVER_OPENAI_API_KEY is not set"`
  - Anthropic as before
- `build_services` uses `models_for(settings)` for `Services.models`.
- `PRICES` gains:
  - `"gpt-6.2-astra": Price(8.00, 40.00, cache_read=0.40, cache_write=8.00)`
  - `"gpt-6-luna": Price(0.10, 0.50, cache_read=0.01, cache_write=0.10)`

  OpenAI has no cache-write charge, and this adapter never reports cache writes. The
  over-272K long-context rate is not modelled: ledger it as a minor, like Haiku's tier.

- [ ] **Step 1: Write the failing tests.**
  - `test_models_follow_the_provider`:
    - `openai` gives `("gpt-6.2-astra", "gpt-6-luna")`, and `anthropic` gives the Claude
      ids.
    - An explicit `main_model` wins over the default.
  - `test_build_llm_openai_with_and_without_a_key`:
    - With a key (`"test-key-not-real"`), the result is an `OpenAILLM` whose `provider` is
      `"openai"`.
    - Without one it's `None`, and `caplog` contains `"TALEWEAVER_OPENAI_API_KEY"` but not
      the key's value.
  - `test_openai_prices`: one million output tokens on `gpt-6.2-astra` costs `$40.000000`.
    600K cached input on `gpt-6-luna` costs `$0.006000`.
  - `test_live_openai.py`, marked `live` and skipped unless `TALEWEAVER_LIVE_OPENAI=1`:
    - `test_live_structured_stream_and_turn_plan` uses `gpt-6-luna` at effort `low`.
    - The structured `Weather` reply works.
    - The `TurnPlan` schema is accepted, with "Plan nothing: the player waits".
    - A one-tool round trip works, with `find_content` over a stub returning `"potion — Potion"`.
    - Streaming returns text with usage.
    - This proves the schema compiles and that the stateless tool loop with reasoning works.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Also document the variables in `.env.example`:
  `TALEWEAVER_LLM_PROVIDER=anthropic` (or `openai`), `TALEWEAVER_OPENAI_API_KEY=`, and
  `TALEWEAVER_MAIN_MODEL=` / `TALEWEAVER_CHEAP_MODEL=` empty for the provider's defaults.

- [ ] **Step 4: Run the whole gate** → PASS. The live test is opt-in: never run it from the
  assistant. The owner runs it with their own key.

- [ ] **Step 5: Commit**
  `git commit -m "feat(brain): choose Anthropic or OpenAI, with OpenAI prices and a live check"`

---

## Settled here

- **`store=False`:** no game text stays at the provider. Reasoning travels back in `input`.
- **One system string:** OpenAI takes `instructions`. The 5b system blocks keep their
  stable order, so OpenAI's automatic prefix caching works. `prompt_cache_key` groups
  requests with the same system text without sending an identifier.
- **Sampling:** no `temperature` or other sampling parameters, matching the Anthropic adapter.
- **Retries:** the SDK's default retries stay on for both providers. The port's `retryable`
  covers what's still failing after them.
