# Plan 5a: Brain Plumbing — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lay everything the GM turn (Plan 5b) needs, except the turn itself:

- **A model port:** a provider-neutral `LLMClient` that does structured replies (with
  read-only lookup tools) and streamed text. It comes with a scripted fake for tests.
- **The Anthropic adapter:** Claude Opus 5.5 by default, using structured outputs,
  streaming, prompt caching, effort, refusal handling and server-side fallbacks.
- **Metering:** every model call writes a `usage` row priced in dollars.
- **Spending limits:** a daily and monthly limit per player, checked before any call.
  `/cost` shows a player their own spend.
- **Stored story:** story blocks with a per-game `seq`. On reconnect the client sends
  `after_seq`, and the server replays what the client missed. The placeholder replies are
  stored too, so a reopened game shows its story so far.

**Architecture:** Plan 5 (spec §8, §16 milestone 5) is split in three:
- **5a (this plan):** the plumbing.
- **5b:** the turn: plan → resolve → narrate → record, the opening, `/retry`, and live
  narration.
- **5c:** memory (entities, facts, threads), the memory keeper worker, embeddings, the
  recap, and the OpenAI adapter.

This plan's structure:
- **The port** lives in `domain/llm.py`. Only `adapters/llm/anthropic.py` imports
  `anthropic`, which the confinement table already enforces.
- **`MeteredLLM`** is a decorator in `application/`. It writes usage in its own unit of
  work, so money spent is recorded even when the turn that spent it rolls back.

**Tech Stack:** the `anthropic` Python SDK (1.x, async client, beta messages), pydantic 2,
SQLAlchemy Core and Alembic.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`: §8 (brain), §8.4
(models, cost, limits), §11 (resync with `after_seq`) and §18 #6 (limits).

**Claude API facts this plan relies on** (from the `claude-api` skill, cached
2026-11-03; re-check them when implementing):
- **Models and prices:** the main model is `claude-opus-5-5` ($4 input / $20 output per
  million tokens, cache reads $0.20). The cheap model is `claude-haiku-5-5`
  ($0.10 / $0.50, cache reads $0.01). Model ids are used exactly as written, with no date
  suffixes.
- **Thinking and effort:** Opus 5.5 always thinks. **Never send `thinking`** at all,
  because `disabled` and `budget_tokens` both return a 400. Control depth with
  `output_config.effort`, whose **default is `medium`**, so always send it explicitly.
- **No forced tools:** forced `tool_choice` (`any` or `tool`) returns a 400. Get JSON
  with `output_config.format` (`json_schema`), which works together with `tools`.
- **No prefill:** assistant prefill returns a 400.
- **Refusals:** check `stop_reason == "refusal"` before reading the content. On
  `claude-opus-5-5`, `claude-opus-5` and `claude-sonnet-5-5`, send server-side fallbacks
  by default: `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`, on
  `client.beta.messages.*`. Claude Haiku 5.5 has no server-side fallback.
- **Caching:** `cache_control: {"type": "ephemeral"}` on the last stable system block.
  Keep the tool order deterministic. Verify with `usage.cache_read_input_tokens`.
- **Streaming:** `async with client.beta.messages.stream(...) as stream`, then
  `async for text in stream.text_stream`, then `await stream.get_final_message()`.

## Global Constraints

- **Provider-neutral core:**
  - Domain and application code know only the `LLMClient` port.
  - Provider names, model ids and prices are settings or data, never constants inside
    use cases.
  - Tests never call a real model. One live smoke test is opt-in
    (`TALEWEAVER_LIVE_ANTHROPIC=1` plus the key from the environment).
- **Secrets:**
  - The API key comes only from `TALEWEAVER_ANTHROPIC_API_KEY`.
  - It is never logged, and never in an error, a usage row or a test fixture.
  - `.env` is never read by tests or tools.
- **Money:**
  - Costs are `Decimal` with 6 decimal places, stored as `numeric(12,6)`.
  - Price tables are $ per million tokens.
  - The day is the UTC calendar day, and the month is the UTC calendar month.
- **The limit check** runs before any model call for a player. A player over a limit gets
  `SpendLimitError` (a `DomainError`) whose message names the reset time:
  "You've reached today's play budget. It resets at 00:00 UTC." or the month version.
- **Gates:** the full suite `uv run pytest -q` stays green, and every task's completion
  run is the full suite.
- **Commit messages** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **The model refuses, is cut off, or the API is down or rate-limited:** each becomes a
   typed `LLMError` (`LLMRefusal`, `LLMCutOff`, `LLMUnavailable`) with a player-safe
   message. Nothing raw from the SDK escapes the adapter, and the key never appears
   (Task 2).
2. **A structured reply that doesn't match the schema** (bad JSON, missing field, a stop
   in the middle) raises `LLMError`. It is never accepted half-parsed (Tasks 1 and 2).
3. **A lookup tool that raises or gets bad input:** the error goes back to the model as
   a `tool_result` with `is_error`, the loop continues, and the rounds are capped at 4
   (Task 2).
4. **A turn that rolls back after the model was paid:** the usage row is still written,
   because it uses a separate unit of work (Task 3).
5. **A reconnect with `after_seq` from another game, from the future, or negative:** the
   server sends only blocks with a higher seq from *this* game, and nothing for a future
   seq. Old clients that send `after_seq=0` get the history, capped at the last 200
   blocks (Task 4).

---

## File Structure

```
packages/server/src/taleweaver_server/
  domain/llm.py                SystemBlock, ChatMessage, Prompt, ModelCall, LLMUsage, Structured, Streamed,
                               LookupTool, LLMClient (Protocol), LLMError/LLMRefusal/LLMCutOff/LLMUnavailable
  domain/models.py             + UsageRecord, StoredBlock, NewBlock; User gains daily/monthly limits
  domain/ports.py              + UsageRepository, StoryRepository; UnitOfWork.usage/.story
  application/schema.py        strict_json_schema(model) (Anthropic/OpenAI strict-mode JSON schema)
  application/metering.py      Price, PRICES, cost_of(usage, model), MeteredLLM, SpendLimitError, CheckSpend
  adapters/llm/__init__.py
  adapters/llm/anthropic.py    AnthropicLLM(client, *, fallback_models)
  adapters/db/…                usage + story_blocks tables, users limit columns, repos; migration 0004
  application/play.py          stored placeholder blocks; backlog; /cost panel
  entrypoints/wiring.py        build_llm(settings) -> LLMClient | None; Services gain llm, check_spend, …
  config.py                    + llm_provider, main_model, cheap_model, default_daily_limit_usd, default_monthly_limit_usd
packages/server/tests/  llm_fakes.py (ScriptedLLM), test_llm_port.py, test_anthropic_adapter.py,
  test_metering.py, test_story_store.py (+ contract cases), test_play_ws.py (+ resync cases),
  test_live_anthropic.py (opt-in)
packages/client/src/taleweaver_client/connection.py, ui/play.py   remember last seq; reconnect with after_seq
```

---

### Task 1: The model port, a scripted fake, and strict schemas

**Files:** create `domain/llm.py`, `application/schema.py` and `tests/llm_fakes.py`.
Tests go in `test_llm_port.py`.

**Interfaces (Produces):**
- **Prompt types** (frozen dataclasses):
  - `SystemBlock(text: str, cache: bool = False)`
  - `ChatMessage(role: Literal["user","assistant"], text: str)`
  - `Prompt(system: tuple[SystemBlock, ...], messages: tuple[ChatMessage, ...])`
- **`ModelCall(role: str, model: str, effort: Literal["low","medium","high","xhigh","max"], max_tokens: int)`:**
  `role` names the brain role, such as `"decide"`, `"narrate"` or `"memory"`, for
  metering.
- **`LLMUsage(input_tokens: int, output_tokens: int, cache_read_tokens: int = 0, cache_write_tokens: int = 0)`**
  with `__add__`.
- **Results:**
  - `Structured[T](value: T, usage: LLMUsage, model: str)`, where `model` is the model
    that actually answered, which may be a fallback.
  - `Streamed(text: str, usage: LLMUsage, model: str)`
- **`LookupTool`** (frozen):
  - `name`, `description`, `input_model: type[BaseModel]`
  - `run: Callable[[BaseModel], Awaitable[str]]`
- **`LLMClient` (Protocol):**
  - `provider: str`
  - `async structured(call, prompt, schema: type[T], tools: Sequence[LookupTool] = ()) -> Structured[T]`
  - `async stream_text(call, prompt, on_text: Callable[[str], Awaitable[None]]) -> Streamed`
- **Errors:**
  - `LLMError(Exception)` with `.player_message` (default "The game master is having
    trouble — please try again.") and `.retryable: bool`
  - `LLMRefusal(LLMError)` with `.category: str | None`, and `retryable=False`
  - `LLMCutOff(LLMError)`
  - `LLMUnavailable(LLMError)` with `retryable=True`
- **`strict_json_schema(model: type[BaseModel]) -> dict`:**
  - every object gets `additionalProperties: false`
  - every property is required
  - `$defs` are inlined or kept as `$ref`, and both providers accept either
  - it raises `TypeError` if a field has a default, because strict mode can't express
    defaults; brain reply models use required nullable fields instead
- **`ScriptedLLM`** (tests): built from a list of scripted replies, in order:
  - each `structured` call pops a `BaseModel` instance or JSON string, or an `LLMError`
    to raise
  - each `stream_text` call pops a `str`, which it streams in 3 chunks through `on_text`,
    or an `LLMError`
  - it records the `(call, prompt)` pairs
  - lookup tools listed in a reply as `("tool", name, input_dict)` tuples are run before
    the final value, and their output is recorded

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_strict_schema_closes_objects_and_requires_all`:** nested models and
  `list[Model]` included.
- **`test_strict_schema_rejects_defaults`**
- **`test_usage_adds`**
- **`test_scripted_llm_structured_runs_tools_then_returns`**
- **`test_scripted_llm_stream_chunks_and_errors`**
- **`test_llm_error_messages_are_player_safe`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(brain): provider-neutral model port, strict schemas and a scripted fake`

---

### Task 2: The Anthropic adapter

**Files:**
- Create `adapters/llm/{__init__,anthropic}.py`.
- Add `anthropic>=1.0` to the server's dependencies.
- Tests: `test_anthropic_adapter.py` and `test_live_anthropic.py` (opt-in).

**Interfaces:**
- **`AnthropicLLM(client: anthropic.AsyncAnthropic, *, fallback_models: frozenset[str] = FALLBACK_MODELS)`:**
  - `provider = "anthropic"`
  - `FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}`
- **Every request:**
  - goes through `client.beta.messages`
  - sends `model`, `max_tokens`, `output_config={"effort": call.effort, ...}`
  - sends `system` as a list of text blocks, with `cache_control: {"type": "ephemeral"}`
    on the **last** block whose `cache` is True
  - sends `messages` as `[{role, content}]`
  - **never** sends `thinking`, `temperature` or `tool_choice`
  - when the model is in `fallback_models`, also sends
    `betas=["server-side-fallback-2026-07-01"]` and `fallbacks="default"`
- **`structured`:**
  - It sends `output_config.format = {"type": "json_schema", "schema": strict_json_schema(schema)}`.
  - Tools are sent as `{"name","description","input_schema": strict_json_schema(input_model), "strict": True}`,
    in the given order.
  - **Loop:**
    - on `tool_use`: validate the input with `input_model`, run the tool, and append the
      assistant content plus **one** user message holding every `tool_result`. Invalid
      input or a raising tool gives `is_error: True` with a short text.
    - on `end_turn`: parse the first text block's JSON with `schema.model_validate_json`.
      A failure raises `LLMError`.
  - **Maximum 4 rounds,** then `LLMError("the game master took too long")`.
  - Usage is summed over all the rounds.
- **`stream_text`:**
  - `async with client.beta.messages.stream(...)`
  - each text chunk goes to `on_text`
  - the final message comes from `get_final_message()`
  - the stop reason is checked on the final message
- **Stop reasons:**
  - `refusal` raises `LLMRefusal(category=stop_details.category if present)`
  - `max_tokens` raises `LLMCutOff`
  - `pause_turn` is not expected without server tools, so it raises `LLMError`
- **SDK errors:**
  - `APIConnectionError`, `RateLimitError`, `InternalServerError` and any status ≥ 500
    raise `LLMUnavailable`
  - other `APIStatusError`s raise `LLMError(retryable=False)`, logged with
    `status_code` and `request_id` only
- **Usage:** read from `usage.input_tokens`, `output_tokens`, `cache_read_input_tokens`
  and `cache_creation_input_tokens`, with None counted as 0.
- **The answering model:** taken from `message.model`, which is a fallback model when one
  served the request.

- [ ] **Step 1: Write the failing tests**

These use a fake SDK client (a `SimpleNamespace` with `beta.messages.create` and
`beta.messages.stream`) that records kwargs and returns scripted message objects:
- **`test_request_shape_effort_caching_no_thinking_and_fallbacks`:** Opus gets
  fallbacks and Haiku doesn't.
- **`test_structured_reply_parses_and_sums_usage`**
- **`test_lookup_tool_round_trip_and_errors_go_back_as_is_error`:** Review Focus #3.
- **`test_round_cap`**
- **`test_bad_json_is_llm_error`:** Review Focus #2.
- **`test_refusal_cut_off_and_sdk_errors_map_to_typed_errors`:** Review Focus #1.
  Build real `anthropic` exception instances with a fake `httpx2` response.
- **`test_stream_text_streams_chunks_and_reports_usage`**

`test_live_anthropic.py` is marked `live` and skipped unless
`TALEWEAVER_LIVE_ANTHROPIC=1`. It makes one tiny structured call and one stream call on
`claude-haiku-5-5` with effort `low`, then asserts the result types and a non-zero
`output_tokens`.

Register the `live` marker in pytest, and make the default `addopts` exclude it
(`-m "not live"`).

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(brain): Anthropic adapter with structured outputs, streaming, caching and fallbacks`

---

### Task 3: Metering and spending limits

**Files:**
- Create `application/metering.py`.
- Modify `config.py`, `domain/{models,ports}.py`, the db tables, repositories and unit of
  work, `fakes.py`, `application/play.py` (`/cost`), `application/views.py` and
  `entrypoints/wiring.py`.
- Create migration `0004_usage_and_limits.py`.
- Tests: `test_metering.py`, plus contract cases.

**Interfaces:**
- **`Price(input: Decimal, output: Decimal, cache_read: Decimal, cache_write: Decimal)`:**
  $ per million tokens.
- **`PRICES: dict[str, Price]`:**
  - `claude-opus-5-5`: 4 / 20 / 0.20 / 5.00
  - `claude-sonnet-5-5`: 2 / 10 / 0.10 / 2.50
  - `claude-haiku-5-5`: 0.10 / 0.50 / 0.01 / 0.125
- **`cost_of(usage, model) -> Decimal`:** an unknown model costs 0 and logs a warning
  once. Quantize to 6 places.
- **`UsageRecord(id, user_id, game_id: UUID | None, role, provider, model, usage: LLMUsage, cost_usd: Decimal, created_at)`**
- **`UsageRepository`:**
  - `add(record)`
  - `spent(user_id, since: datetime) -> Decimal`
  - `for_game(game_id) -> Decimal`
- **Tables:**
  - `usage`: `id`, `user_id` (foreign key, indexed with `created_at`), `game_id`
    (nullable foreign key, `ON DELETE SET NULL`), `role`, `provider`, `model`, the four
    token counts, `cost_usd numeric(12,6)`, `created_at`
  - `users` gains `daily_limit_usd` and `monthly_limit_usd`, both `numeric(10,2)` and
    nullable
- **Settings:**
  - `llm_provider: Literal["anthropic","none"] = "anthropic"`
  - `main_model = "claude-opus-5-5"`, `cheap_model = "claude-haiku-5-5"`
  - `default_daily_limit_usd: Decimal = 2`, `default_monthly_limit_usd: Decimal = 20`
- **`SpendLimitError(DomainError)`**
- **`CheckSpend(uow_factory, clock, defaults: tuple[Decimal, Decimal])`:**
  `async execute(user_id) -> None` raises `SpendLimitError` when the spend since the UTC
  day start is at or over the daily limit (the user's own, else the default), and the
  same for the month.
- **`MeteredLLM(inner: LLMClient, uow_factory, clock, *, user_id: UUID, game_id: UUID | None)`:**
  wraps every call and writes a `UsageRecord` in **its own** unit of work after the call
  returns. A call that raises writes nothing, since the provider bills nothing for it.
- **`/cost`:** `views.cost_panel(today, month, limits)` gives the rows
  `("Today", "$0.42 of $2.00")` and `("This month", "$3.10 of $20.00")`.
  `PlayCommands.panel("cost")` computes them from the repository.

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_cost_of_known_models_and_cache_tokens`:** 1M input on Opus costs $4.000000.
- **`test_unknown_model_costs_nothing`**
- **`test_metered_llm_records_usage_even_if_the_turn_rolls_back`:** Review Focus #4.
  The outer unit of work raises after the call, and the usage row is still there.
- **`test_check_spend_daily_then_monthly_with_user_override_and_reset_messages`**
- **Contract cases:** `usage.add`, `spent(since)` and `for_game` on both backends.
- **`test_cost_panel_rows`**
- **`test_ws_cost_command`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes, including the metadata-vs-migration diff.

- [ ] **Step 3: Commit:** `feat(brain): usage metering with prices and per-player spending limits`

---

### Task 4: Stored story and resync

**Files:**
- Modify `domain/{models,ports}.py`, the db tables, repositories and unit of work
  (`story_blocks`, migration `0005_story_blocks.py`), `fakes.py`,
  `application/play.py`, `entrypoints/api/play.py`, the client's `connection.py` and
  `ui/play.py`, and `client_fakes.py`.
- Tests: `test_story_store.py`, contract cases, and `test_play_ws.py`,
  `test_play_screen.py` and `tests/test_client_server.py` cases.

**Interfaces:**
- **`NewBlock(kind: StoryKind, text: str, speaker: str | None = None)`** and
  **`StoredBlock(game_id, seq: int, turn: int, kind, text, speaker, created_at)`**
- **`StoryRepository`:**
  - `append(game_id, turn: int, blocks: Sequence[NewBlock], at: datetime) -> list[StoredBlock]`:
    seq continues from `last_seq + 1`, so the caller holds the game lock
  - `after(game_id, after_seq: int, limit: int = 200) -> list[StoredBlock]`: the
    **last** `limit` blocks with a higher seq, in ascending order
  - `last_seq(game_id) -> int`
- **Table `story_blocks`:** `game_id` (foreign key, cascade), `seq` bigint, `turn` int,
  `kind` text, `text` text, `speaker` text nullable, `created_at`. Primary key
  (`game_id`, `seq`).
- **`PlayCommands`:**
  - `placeholder_reply` now **stores** the player block and the system block, under the
    game lock, and returns `StoryBlock`s carrying their seqs
  - `backlog(game_id, owner_id, after_seq) -> list[StoryBlock]`: a negative `after_seq`
    counts as 0
- **WebSocket:** after `Welcome`, the server sends `backlog(after_seq=hello.after_seq)`.
- **Client:**
  - `ConnectionFactory` becomes `(base, token, game_id, after_seq) -> ...`, and
    `PlayConnection.open` already takes `after_seq`
  - `PlayScreen` keeps `last_seq`, the highest seq written, and reconnects with it
  - a block whose seq is at or below `last_seq` is skipped
  - blocks with `seq=None` are always shown

- [ ] **Step 1: Write the failing tests**

The cases:
- **Contract cases:** `append` numbers from 1, continues across calls, and keeps games
  separate; `after` respects the limit and order; `last_seq` of an empty game is 0.
- **`test_backlog_on_hello`:** play two actions, reconnect with `after_seq=0`, and get
  4 blocks. Reconnect with `after_seq=2` and get 2.
- **`test_resync_edge_cases`:** a future seq gives none, a negative one gives all, and a
  seq from another game is ignored (Review Focus #5).
- **`test_client_reconnect_sends_last_seq_and_skips_duplicates`:** a pilot test with a
  `FakeConnection` that records `after_seq`.
- **`test_reopened_game_shows_the_story_so_far`:** a workspace e2e test.

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(play): stored story with per-game seq and resync on reconnect`

---

### Task 5: Wiring and the live smoke test

**Files:** modify `entrypoints/wiring.py` and `entrypoints/serve.py`, update
`.env.example` and `CLAUDE.md`, and test in `test_wiring.py`.

**Interfaces:**
- **`build_llm(settings) -> LLMClient | None`:**
  - with `llm_provider == "anthropic"` and a key, it returns
    `AnthropicLLM(anthropic.AsyncAnthropic(api_key=key))`
  - with `"none"` or no key, it returns `None`, and the server logs "GM disabled: no
    model configured" once at start-up
- **`Services`** gains `llm: LLMClient | None`, `check_spend: CheckSpend` and
  `models: tuple[str, str]` (main and cheap).
- **`.env.example`** documents `TALEWEAVER_LLM_PROVIDER`, `TALEWEAVER_MAIN_MODEL`,
  `TALEWEAVER_CHEAP_MODEL` and the two default limits. The existing
  `TALEWEAVER_ANTHROPIC_API_KEY` line stays empty.
- **`CLAUDE.md`** gains how to run the live test:
  `TALEWEAVER_LIVE_ANTHROPIC=1 uv run pytest -m live`, with the key exported in the
  shell, never written into a file the assistant reads.

- [ ] **Step 1: Write the failing tests**

The cases:
- **`test_build_llm_without_key_is_none`**
- **`test_build_llm_with_key_builds_anthropic`:** the key comes from settings, and the
  client is constructed but not called.
- **`test_services_expose_models_and_check_spend`**

- [ ] **Step 2: Run the tests and check that they fail.** Then implement, then run
`uv run pytest -q` and check that it passes.

- [ ] **Step 3: Commit:** `feat(brain): wire the model client and spending checks into the server`

---

## After this plan

Plan 5b (the GM turn):
- `TurnPlan` and its operation set (checks, rewards and fees by tier, items, time,
  movement, suggestions)
- Resolve with the engine
- the context builder and system prompt
- Decide with lookups, Narrate streamed as `NarrationChunk`, Record in one transaction
- the opening turn, `/retry`, and the client's live narration
