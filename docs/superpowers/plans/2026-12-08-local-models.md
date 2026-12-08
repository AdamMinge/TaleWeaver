# Local Models Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A third GM provider, `local`, for any OpenAI-compatible Chat Completions server.
Every configured provider is usable at once, so an admin can pick local, OpenAI or
Anthropic models per game, and switch them during play.

**Architecture:**
- **Adapter:** `LocalLLM` (`adapters/llm/local.py`) speaks Chat Completions through the
  `openai` SDK pointed at the local server.
- **Router:** `RoutedLLM` (`adapters/llm/router.py`) sends each call to the provider its
  model name belongs to (`local/…`, `gpt-…`, `claude-…`).
- **Choosing models:** settings, pricing, `LiveSettings` and the admin's model checks now
  work with a set of *available* providers instead of one. The admin chooses through the
  game page (with suggestions) and the admin-only `/model` command.

**Tech Stack:** Python 3.12, `openai` SDK (`AsyncOpenAI`, `chat.completions`), `httpx2`
mock transport for wire tests, Jinja admin templates, Docker Compose (`ollama/ollama:0.40.21`).

**Spec:** `docs/superpowers/specs/2026-12-08-local-models-design.md`

## Global Constraints

- Local model names are `local/<server name>`, and the `local/` prefix is stripped before
  sending. `PROVIDER_PREFIXES["local"] = ("local/",)`.
- **Settings:** `TALEWEAVER_LOCAL_URL` (default `""`), `TALEWEAVER_LOCAL_API_KEY`
  (SecretStr, optional), `TALEWEAVER_LOCAL_TIMEOUT` (default `600`, seconds) and
  `TALEWEAVER_LOCAL_REASONING_EFFORT` (default `""`: not sent).
- **The default provider:** `llm_provider` gains `"local"`. With it, `main_model` and
  `cheap_model` must both be `local/…` names, or the server refuses to start.
- **Availability:** anthropic and openai with a non-empty key; local with a non-empty URL.
- **Pricing:** `local/…` costs $0, with no warning. Any other unpriced model is still
  charged at the dearest rate.
- **The client:** `AsyncOpenAI(..., max_retries=0)`.
- **Structured replies:** at most 4 rounds, tool rounds and the one corrective retry
  included.
- **The model list:** the local server's model list is fetched with a 3-second timeout.
- **No real models in tests:** the live test is opt-in with `TALEWEAVER_LIVE_LOCAL=1`.
- **Rules from `CLAUDE.md`:**
  - a new confinement row goes in `tests/confinement.py` `RULES`
  - layers: domain ← application ← adapters ← entrypoints
  - modules stay at most 650 lines
  - test modules import only `*_helpers.py`
- Finish with the full `uv run pytest -q`. Commit per task on branch `local-models`;
  never merge into `main`.

## Review Focus

- **A thinking model** (qwen3 and others) puts `<think>…</think>` before its JSON or its
  prose. The structured reply parses, and the narration never shows the thought.
  Tested in Task 2.
- **The server is up but the model isn't pulled** (HTTP 404). The admin sees a log line
  naming the model, the player sees the GM's usual trouble line, and the error is not
  retried. Tested in Task 2.
- **A game set to local models after the server lost `TALEWEAVER_LOCAL_URL`.** The
  game falls back to the server's models with a warning, instead of failing every turn.
  Tested in Task 4.
- **A server that ignores `include_usage` while streaming:** usage counts as zero, and
  nothing crashes. Tested in Task 2.
- **`/model local/`** (a prefix with no name), or a model of an unavailable provider:
  refused with a message for the admin, and the game's models are unchanged.
  Tested in Tasks 4 and 5.

---

### Task 1: Naming, settings and pricing

**Files:**
- Modify: `packages/server/src/taleweaver_server/domain/llm.py`
  (`PROVIDER_PREFIXES`, new `local_name`)
- Modify: `packages/server/src/taleweaver_server/config.py`
  (four settings, `llm_provider` literal, `available_providers`, `check_models`, `check_local`)
- Modify: `packages/server/src/taleweaver_server/application/metering.py` (`cost_of`)
- Test: `packages/server/tests/test_llm_port.py`, `packages/server/tests/test_config.py`
  (or the module that tests `load_settings` today), `packages/server/tests/test_metering.py`

**Interfaces:**
- Produces:
  - `domain.llm.LOCAL_PREFIX = "local/"`
  - `domain.llm.local_name(model: str) -> str`: the name without the prefix
  - `config.available_providers(settings: Settings) -> frozenset[str]`
  - `Settings.local_url: str`, `Settings.local_api_key: SecretStr | None`,
    `Settings.local_timeout: float`, `Settings.local_reasoning_effort: str`

- [ ] **Step 1: Write the failing tests**

```python
def test_local_names_carry_their_provider() -> None:
    assert provider_named_by("local/qwen3:8b") == "local"
    assert local_name("local/qwen3:8b") == "qwen3:8b"


def test_providers_are_available_when_configured() -> None:
    s = settings(openai_api_key="k", local_url="http://ollama:11434/v1")
    assert available_providers(s) == {"openai", "local"}
    assert available_providers(settings()) == frozenset()


def test_a_local_default_needs_local_models() -> None:
    with pytest.raises(SettingsError, match="local models"):
        settings(llm_provider="local", local_url="http://x/v1")  # no models named
    ok = settings(
        llm_provider="local",
        local_url="http://x/v1",
        main_model="local/qwen3:8b",
        cheap_model="local/qwen3:4b",
    )
    assert ok.main_model == "local/qwen3:8b"


def test_a_default_model_must_belong_to_an_available_provider() -> None:
    with pytest.raises(SettingsError, match="local"):
        settings(llm_provider="openai", openai_api_key="k", main_model="local/qwen3:8b")
    settings(
        llm_provider="openai",
        openai_api_key="k",
        local_url="http://x/v1",
        main_model="local/qwen3:8b",
        cheap_model="gpt-6-luna",
    )  # fine


def test_local_models_are_free_and_unknown_ones_still_dear() -> None:
    usage = LLMUsage(1_000_000, 1_000_000)
    assert cost_of(usage, "local/qwen3:8b", PRICES) == 0
    assert cost_of(usage, "mystery-model", PRICES) > 0
```

`settings(**kw)` is the local helper the existing config tests use: `load_settings` with
`_env_file=None`, a database URL and a token secret.

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest -q packages/server/tests/test_llm_port.py packages/server/tests/test_metering.py -k "local or available or dear"`
Expected: FAIL (`local_name` and `available_providers` are undefined)

- [ ] **Step 3: Implement**
  - The prefix and `local_name`.
  - The settings.
  - `available_providers`.
  - `check_models` now refuses a model whose named provider isn't in
    `available_providers(settings)`. Keep the existing message shape: "{setting} names a
    {provider} model, but …".
  - When `llm_provider == "local"` and either model is empty or not a `local/…` name:
    `SettingsError("llm_provider local needs main_model and cheap_model: name local models, such as local/qwen3:8b")`.
  - `cost_of` returns `Decimal(0)` for `provider_named_by(model) == "local"`, before any
    price lookup.

- [ ] **Step 4: Run the tests to verify they pass**, along with the existing config and
  metering tests. Expected: PASS.

- [ ] **Step 5: Commit** `feat(llm): local model names, settings and free pricing`

---

### Task 2: The local adapter

**Files:**
- Create: `packages/server/src/taleweaver_server/adapters/llm/local.py`
- Modify: `tests/confinement.py` (`"openai"` row gains `"taleweaver_server.adapters.llm.local"`)
- Test: `packages/server/tests/test_local_wire.py` (new),
  `packages/server/tests/test_live_local.py` (new, opt-in)

**Interfaces:**
- Consumes: `local_name`, `run_lookup`, `parse_reply`, `strict_json_schema`, the
  `domain.llm` types.
- Produces: `LocalLLM(client: openai.AsyncOpenAI, *, reasoning_effort: str = "")`, with
  `provider = "local"`, `structured(...)`, `stream_text(...)` (the `LLMClient` port), and
  `async models() -> list[str]` (the server's ids prefixed `local/`, sorted; raises
  `LLMUnavailableError` when unreachable).

- [ ] **Step 1: Write the failing wire tests.** They drive the real SDK over an
  `httpx2.MockTransport`, as `test_openai_wire.py` does. They assert:
  - `test_request_shape`:
    - POST `/v1/chat/completions`, with model `"qwen3:8b"` (prefix stripped)
    - the first message is `{"role": "system", "content": "rules\n\nsetting"}`, then the
      user message
    - `max_tokens` equals the call's
    - `response_format.type == "json_schema"` and `json_schema.strict is True`
    - no `reasoning_effort` key; with `reasoning_effort="none"` given, the body has
      `"reasoning_effort": "none"`
  - `test_structured_reply_and_usage`:
    - the content `'{"intent": "look"}'` gives `Plan(intent="look")`
    - billed `(ModelUsage("local/qwen3:8b", LLMUsage(120, 30)),)`
    - `Structured.model == "local/qwen3:8b"`
  - `test_a_thought_and_a_code_fence_are_cleaned_off`: the content
    ``'<think>hmm</think>\n```json\n{"intent": "look"}\n```'`` parses.
  - `test_a_mismatch_is_asked_again_once`:
    - the first content `'{"nope": 1}'`, the second valid: the value parses
    - the second request ends with an assistant message then a user message containing
      `"didn't match"`
    - two mismatches: `LLMError`, with billed holding both rounds
  - `test_tool_loop_passes_results_back`:
    - a `tool_calls` reply for `find_content` with `{"query": "potion"}`, then a final
      JSON reply
    - the second request carries the assistant `tool_calls` message and a
      `{"role": "tool", "tool_call_id": "c1", "content": "potion — Potion"}`
    - an unknown tool's call gets `"no tool named …"` as its content
  - `test_round_cap`: tool calls forever: `LLMError` after 4 requests.
  - `test_cut_off`: `finish_reason == "length"` raises `LLMCutOffError`.
  - `test_errors_map`, parametrised:

    | Response | Error |
    |---|---|
    | 404 | `LLMError`, not `LLMUnavailableError`, with `"qwen3:8b"` in `str(e)` |
    | 500, 503, 429 | `LLMUnavailableError` |
    | 400 | `LLMError` |
    | connect failure (the transport raises `httpx2.ConnectError`) | `LLMUnavailableError` |

  - `test_stream_text_streams_deltas_and_usage`:
    - SSE chunks "Rain", " falls", then a usage chunk `{prompt_tokens: 50, completion_tokens: 2}`
    - `on_text` gets "Rain", " falls"
    - `Streamed.text == "Rain falls"`, with that usage
  - `test_stream_without_usage_counts_zero`: no usage chunk gives zero usage.
  - `test_stream_drops_a_leading_thought_split_across_chunks`:
    - chunks `"<thi"`, `"nk>plan</th"`, `"ink>Rain"` and `" falls"` give exactly
      "Rain", " falls" in total (the joined `on_text` output is `"Rain falls"`)
    - a `delta.reasoning` field is ignored
  - `test_models_lists_the_servers_models`: `GET /v1/models` with `qwen3:8b` and
    `llama3.2` gives `["local/llama3.2", "local/qwen3:8b"]`.

- [ ] **Step 2: Run** `uv run pytest -q packages/server/tests/test_local_wire.py`.
  Expected: FAIL (no module).

- [ ] **Step 3: Implement `LocalLLM`.** Follow the module layout of `adapters/llm/openai.py`:
  a docstring listing what it relies on, `_billed`, and the error translation.
  - Thinking: strip a leading `<think>…</think>` with
    `re.compile(r"^\s*<think>.*?</think>\s*", re.S)`, and code fences with
    `` ^```(?:json)?\s*|\s*```$ ``.
  - The stream filter is a small class with `feed(text) -> str` and
    `flush() -> str`. It holds text back while what it has so far could still be the
    start of `<think>`, drops everything up to `</think>` once one began, and passes the
    rest through.
  - Errors map from the SDK's typed errors:
    - `APIConnectionError` and `APITimeoutError` become unavailable.
    - `APIStatusError`: a status of 500 or more, or 429, is unavailable. 404 becomes
      `LLMError(f"the local server has no model {name}")`. Anything else is `LLMError`.
  - Every round's usage is billed, including on failure (`e.billed`).

- [ ] **Step 4: Add the confinement row,** and write `test_live_local.py`. It mirrors
  `test_live_openai.py`, skipped unless `TALEWEAVER_LIVE_LOCAL=1`, using
  `TALEWEAVER_LOCAL_URL` and `TALEWEAVER_LOCAL_MODEL`. It checks a structured reply, a
  `TurnPlan`, a lookup, and a stream with no `<think>` in it.

- [ ] **Step 5: Run** the wire tests and `uv run pytest -q tests/test_architecture.py`.
  Expected: PASS.

- [ ] **Step 6: Commit** `feat(llm): a local model adapter over Chat Completions`

---

### Task 3: The router, and metering by model

**Files:**
- Create: `packages/server/src/taleweaver_server/adapters/llm/router.py`
- Modify: `packages/server/src/taleweaver_server/application/metering.py` (`MeteredLLM._record`)
- Modify: `packages/server/src/taleweaver_server/entrypoints/wiring.py`
  (`build_llm`, `keys_set` → `providers_set`, `DEFAULT_MODELS`, `models_for`)
- Test: `packages/server/tests/test_llm_router.py` (new),
  `packages/server/tests/test_metering.py`, the existing wiring tests

**Interfaces:**
- Consumes: `LocalLLM`, `available_providers`, `provider_named_by`.
- Produces:
  - `RoutedLLM(clients: Mapping[str, LLMClient], default: str)`, where `provider` is the
    default, plus `clients` (read-only) for the admin's model list
  - `build_llm(settings) -> LLMClient | None`: a `RoutedLLM` when any provider is available
    and `llm_provider` isn't `none` or `replay`
  - `wiring.local_lister(llm: LLMClient | None) -> Callable[[], Awaitable[list[str]]] | None`:
    the router's local client's `models`
  - `wiring.providers_set(settings) -> dict[str, bool]`, for anthropic, openai and local

- [ ] **Step 1: Write the failing tests**
  - `test_calls_go_to_the_provider_their_model_names`: a router over two fake clients,
    `local` and `openai` (from `llm_fakes`, recording the calls). A `local/x` call reaches
    `local`, and a `gpt-6-luna` call reaches `openai`.
  - `test_an_unprefixed_model_goes_to_the_default`
  - `test_an_unavailable_provider_is_an_error_before_anything_is_sent`: a
    `claude-haiku-5-5` call on the router above raises `LLMError` matching
    `"anthropic"`, and neither fake was called.
  - In `test_metering`, `test_usage_is_recorded_under_the_models_provider`: a
    `MeteredLLM` over a router records a `local/x` call with `provider == "local"`, and a
    `gpt-6-luna` call with `"openai"`.
  - `test_build_llm_routes_every_available_provider`: settings with an OpenAI key and
    `local_url` give a `RoutedLLM` whose `clients` are `{"openai", "local"}`. Settings with
    `llm_provider="none"` give None.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement**
  - The router.
  - `_record` uses `provider_named_by(entry.model) or self.provider`.
  - `build_llm` builds one client per available provider. Local is
    `LocalLLM(openai.AsyncOpenAI(base_url=…, api_key=key or "local", timeout=settings.local_timeout, max_retries=0), reasoning_effort=…)`.
    It logs "GM disabled: no provider is set up (an API key or TALEWEAVER_LOCAL_URL)"
    when none is available, and "GM disabled: the default provider {p} isn't set up" when
    the default isn't available.
  - `DEFAULT_MODELS` has no `local` entry. `models_for` uses the settings' models for
    `local`, which config guarantees.

- [ ] **Step 4: Run** the tests above, the existing wiring tests and
  `uv run mypy packages/server/src`. Expected: PASS, no issues.

- [ ] **Step 5: Commit** `feat(llm): route each call to its model's provider`

---

### Task 4: Choosing models in the admin panel

**Files:**
- Create: `packages/server/src/taleweaver_server/application/model_choices.py`
- Modify: `application/settings.py` (`LiveSettings(..., providers: frozenset[str] = frozenset())`)
- Modify: `application/settings_admin.py` (`check_model`, `SettingsPage.keys`,
  `SaveModels`, `SettingsView`)
- Modify: `application/admin_games.py` (`SetGameModels`)
- Modify: `entrypoints/wiring.py` (pass providers, build `ModelChoices`)
- Modify: `entrypoints/admin/routes/games.py`, `templates/game.html`, `templates/settings.html`
- Test: `packages/server/tests/test_settings.py`, `test_admin_web.py` (or the admin games
  test that renders the game page), `packages/server/tests/test_model_choices.py` (new)

**Interfaces:**
- Consumes: `providers_set`, `local_lister`, `available_providers`.
- Produces:
  - `check_model(model: str, providers: frozenset[str]) -> None`: raises `DomainError`
  - `ModelChoices(live: LiveSettings, providers: frozenset[str], lister: Callable[[], Awaitable[list[str]]] | None)`,
    with:
    - `async refresh() -> list[str]`: lists the local models with a 3-second timeout, and
      keeps the last good list on failure
    - `known() -> list[str]`: the cached list: default models first, then the priced
      models of available providers, then local; no duplicates
    - `providers: frozenset[str]`
  - `Services.model_choices: ModelChoices`

- [ ] **Step 1: Write the failing tests**
  - `test_a_games_models_may_be_any_available_providers`: `LiveSettings(..., providers={"openai","local"})`
    with a game whose models are `local/qwen3:8b` and `gpt-6-luna` returns that pair.
    With providers `{"openai"}`, it returns the server's models (the fallback with a
    warning).
  - `test_check_model_refuses_unavailable_and_empty_local`:
    - `check_model("local/qwen3:8b", {"openai"})` raises a match for "no local model server"
    - `check_model("local/", {"local"})` raises a match for "names no model"
    - `check_model("gpt-6-luna", {"openai"})` passes
  - `test_model_choices_lists_defaults_priced_and_local`:
    - a lister returning `["local/qwen3:8b"]`: after `refresh`, `known()` starts with the
      defaults and contains `local/qwen3:8b`
    - a lister that raises, or sleeps past the timeout (patch the timeout to 0.01): the
      previous list is kept
  - On the admin game page:
    - the response contains `<datalist id="model-choices">` with an option `local/qwen3:8b`
    - both model inputs have `list="model-choices"`
  - On the settings page: rows "anthropic: not set up", "openai: key set" and
    "local: URL set", and no key or URL text.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.**
  - `check_model`'s messages:
    - "{model} is a {named} model, but no {named} model server is set up (TALEWEAVER_LOCAL_URL)." for local
    - "{model} is an {named} model, but this server has no {named} key." for the others
    - "local/ names no model: write local/<name>, such as local/qwen3:8b."
  - The game route awaits `model_choices.refresh()` before rendering, and passes
    `choices`.
  - Update every `LiveSettings(...)` and `check_model(...)` caller.

- [ ] **Step 4: Run** `uv run pytest -q packages/server/tests/test_settings.py packages/server/tests/test_model_choices.py packages/server/tests/test_admin_web.py`
  and mypy. Expected: PASS.

- [ ] **Step 5: Commit** `feat(admin): pick a game's models from any available provider`

---

### Task 5: `/model` in play

**Files:**
- Create: `packages/server/src/taleweaver_server/application/model_command.py`
- Modify: `application/commands.py` (`default_commands(cost_report, model: Command | None = None)`)
- Modify: `application/catalog_commands.py` (suggestions for `model`)
- Modify: `entrypoints/wiring.py`
- Test: `packages/server/tests/test_commands.py`

**Interfaces:**
- Consumes: `SetGameModels.execute(admin, game_id, main, cheap)`,
  `ModelChoices.refresh/known/providers`, `LiveSettings.models_for(game)`.
- Produces: `ModelCommand(set_models: SetGameModels, choices: ModelChoices, live: LiveSettings)`,
  with name `"model"`, usage `"/model [main] [cheap] | reset"`,
  help `"this game's models: show, set or reset (admins)"`, and `admin_only=True`.

- [ ] **Step 1: Write the failing tests**
  - `test_model_is_for_admins_only`: a player gets `unknown command: /model`.
  - `test_model_shows_sets_and_resets`, as an admin:
    - `/model` gives a Panel titled "Models" with rows Main, Cheap,
      Providers (`"local, openai"`) and Choices.
    - `/model local/qwen3:8b` stores main = cheap = `local/qwen3:8b`, and the reply panel
      shows them.
    - `/model local/qwen3:8b gpt-6-luna` stores both.
    - `/model reset` stores `""` and `""`, and the panel says "the server's".
  - `test_model_refuses_what_cant_run`:
    - `/model local/` and `/model claude-haiku-5-5` (no anthropic) give an `ErrorMessage`
      with check_model's text
    - the game's models are unchanged
  - `test_model_suggestions_list_known_models`: as an admin, the catalog entry `model` has
    an `ArgChoice` per `known()` model.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** The panel rows are `("Main", main)`, `("Cheap", cheap)`,
  `("Providers", ", ".join(sorted(providers)))`, and `("Choices", ", ".join(known))`,
  marking the server's models with " (server's)" when the game has none of its own. A
  `DomainError` from `SetGameModels` propagates; the registry turns it into an
  `ErrorMessage`.

- [ ] **Step 4: Run** `uv run pytest -q packages/server/tests/test_commands.py packages/server/tests/test_catalog*.py`.
  Expected: PASS.

- [ ] **Step 5: Commit** `feat(play): /model switches a game's models between turns (admins)`

---

### Task 6: Running a local model, and the bench

**Files:**
- Modify: `deploy/compose.yml` (an `ollama` service and an `ollama-models` volume)
- Modify: `.env.example` (the four `TALEWEAVER_LOCAL_*` lines, commented)
- Modify: `docs/deploy.md` (section "A local model"), `docs/bench.md` (a local line)
- Modify: `tools/bench.py` (`--provider local`)
- Test: `tests/test_deploy.py`, the existing bench test (`tests/test_bench*.py` or
  `packages/server/tests`)

- [ ] **Step 1: Write the failing tests**
  - `test_compose_has_ollama_under_the_local_profile`:
    - `services["ollama"]["profiles"] == ["local"]`
    - `image == "ollama/ollama:0.40.21"`
    - `ports == ["127.0.0.1:11434:11434"]`
    - `"ollama-models:/root/.ollama" in volumes`
    - an nvidia device reservation
    - the api and workers have no `profiles`
  - `test_env_example_lists_local_settings`: the four names are present.
  - `test_deploy_notes_cover_local_models`: "A local model",
    `ollama pull`, `local/qwen3:8b`, `/model` and `--profile local` are present.
  - The bench: `parse(["--provider", "local", "--models", "local/a,local/b"])` needs no
    `--yes-spend`, and `provider_for` builds a router with a local client when
    `TALEWEAVER_LOCAL_URL` is in the environment (monkeypatch).

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** The deploy notes say:
  - the GPU is shared with ComfyUI; stop one, or expect slow turns
  - 8 GB fits 4B–8B models at 4-bit
  - reaching a home GPU from a hosted server works with `tailscale serve`, as for pictures

- [ ] **Step 4: Run** `uv run pytest -q tests/test_deploy.py` and the bench tests.
  Expected: PASS.

- [ ] **Step 5: Commit** `feat(deploy): Ollama under the local profile; the bench measures local models`

---

### Task 7: Live check and the whole gate

- [ ] **Step 1:** Start only the dev `ollama` service:
  `docker compose -f deploy/compose.yml --profile local up -d ollama`. Then pull a model
  that fits beside ComfyUI, `qwen3:4b` or `qwen3:8b`:
  `docker compose -f deploy/compose.yml exec ollama ollama pull qwen3:4b`.
- [ ] **Step 2:** Run
  `TALEWEAVER_LIVE_LOCAL=1 TALEWEAVER_LOCAL_URL=http://127.0.0.1:11434/v1 TALEWEAVER_LOCAL_MODEL=local/qwen3:4b uv run pytest -m live packages/server/tests/test_live_local.py`.
  Expected: PASS. A failure shows a real server's behaviour the wire tests missed: fix
  the adapter, and add a wire test for it.
- [ ] **Step 3:** Bench a real turn with
  `TALEWEAVER_LOCAL_URL=http://127.0.0.1:11434/v1 uv run python tools/bench.py --provider local --models local/qwen3:4b,local/qwen3:4b`.
  Record its reliability and speed for the owner.
- [ ] **Step 4:** Stop the service (`docker compose -f deploy/compose.yml stop ollama`).
  The pulled model stays in the volume.
- [ ] **Step 5:** Run the full gate, `uv run pytest -q`, and expect every test to pass.
  Update `README.md` (the GM line: "Anthropic, OpenAI or a local model") and `CLAUDE.md`
  (the commands and the live-test line). Commit
  `docs: local models in the README and CLAUDE.md`. Leave the branch unmerged.
