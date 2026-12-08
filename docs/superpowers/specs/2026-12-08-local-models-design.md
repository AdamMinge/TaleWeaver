# Local models: a GM that runs on your own machine

Status: approved by delegation (2026-12-08). The owner asked for an adapter for a local
model, so that local, OpenAI and Anthropic can each be picked and compared during play,
and handed the design, plan and implementation over while away. Merging into `main` waits
for the owner. Calls marked *designer's call* are the designer's, not the owner's.

## 1. Intent

Playing costs money: on the owner's games a turn costs about $0.10 (planning about $0.058
and narration about $0.038, both on `gpt-6.2-astra`). The owner wants a GM that runs on a
local model, and wants to try it in real play against the cloud models before deciding
anything.

### Goals

- A third provider, **local**: any server that speaks the OpenAI-compatible Chat
  Completions API (Ollama, llama.cpp's `llama-server`, LM Studio, vLLM).
- **Every configured provider is available at once.** A game can play on local, OpenAI
  or Anthropic models, and an admin can switch a game's models between turns, both in the
  admin panel and from the game itself.
- Local calls cost $0 and never hit a spend limit.
- The dev stack can run Ollama itself, and the bench can measure a local model.

### Non-goals

- No change to the GM's prompts, roles or turn loop. A local model gets the same
  instructions and schemas as the cloud ones.
- No model shipped with the project, and no automatic download.
- No local embeddings: memory search stays as it is.
- No player-facing model picker. Choosing models stays an admin's job, as today.

### Anti-goals

- A game must never fail silently. A local model that is missing, unreachable or too
  weak to produce a valid plan surfaces as the GM's usual error ("having trouble",
  "can't be reached"), and the admin can switch the game back with one command.
- A cloud model must never be billed as local, or the reverse.

## 2. Constraints

- The OpenAI adapter uses OpenAI's **Responses API** with encrypted reasoning. Local
  servers implement **Chat Completions**, so the local provider needs its own adapter.
  It can still use the `openai` SDK, pointed at the local server (`base_url`).
- Structured replies must stay strict: the turn plan is a large JSON schema (a union of
  23 operations). Local servers constrain decoding to a JSON schema given as
  `response_format: {"type": "json_schema", ...}`, which keeps the reply valid JSON. A
  weak model's choices can still be wrong, and the rules engine rejects those as today.
- The laptop's GPU has 8 GB, shared with ComfyUI (SDXL). The docs say so plainly; the
  code doesn't try to manage it.
- `tests/confinement.py`: `openai` may be imported only by named modules. A new row is
  added for the local adapter.
- No real models in tests: the adapter is tested over a mock HTTP transport, like the
  OpenAI adapter. A live test is opt-in.

## 3. Approaches

1. **A Chat Completions adapter, plus a router over every configured provider (chosen).**
   Model names carry their provider (`local/qwen3:8b`, `gpt-…`, `claude-…`). A router
   sends each call to its provider's client. This is the only approach that lets one
   server compare providers game by game, or turn by turn, which is what the owner asked
   for.
2. **A third provider, but still one provider per server.** Simpler, but comparing local
   with OpenAI would mean editing `.env` and restarting between games.
3. **Point the OpenAI adapter at the local server.** It doesn't work: local servers don't
   implement the Responses API with encrypted reasoning that the adapter depends on.

## 4. Design

### 4.1 Naming

A local model is named `local/<the server's own name>`, for example `local/qwen3:8b`.
The prefix routes the call, and is stripped before the request goes out.
`PROVIDER_PREFIXES` gains `"local": ("local/",)`.

### 4.2 Settings

| Setting | Default | Meaning |
|---|---|---|
| `TALEWEAVER_LOCAL_URL` | `""` | the server's OpenAI-compatible base URL, such as `http://ollama:11434/v1`; empty: no local provider |
| `TALEWEAVER_LOCAL_API_KEY` | none | sent as a Bearer token, for servers that want one (LM Studio, vLLM); Ollama doesn't |
| `TALEWEAVER_LOCAL_TIMEOUT` | `600` | seconds to wait for one call; local models are slow |
| `TALEWEAVER_LOCAL_REASONING_EFFORT` | `""` | when set, sent as `reasoning_effort` (for example `none` or `low`); empty: not sent |

`TALEWEAVER_LLM_PROVIDER` gains `local`. It still names the **default** provider, whose
models a game uses when an admin set none. There are no default local models: with
`llm_provider=local`, `TALEWEAVER_MAIN_MODEL` and `TALEWEAVER_CHEAP_MODEL` must name
local models, and the server refuses to start otherwise.

A provider is **available** when it is configured: OpenAI or Anthropic with an API key,
local with a URL. `check_models` now refuses a default model whose provider isn't
available. Before, it refused any provider but the default one.

### 4.3 The local adapter (`adapters/llm/local.py`, `LocalLLM`)

`openai.AsyncOpenAI(base_url=…, api_key=… or "local", timeout=…, max_retries=0)`,
`client.chat.completions.create`. *Designer's call:* `max_retries=0`, because a local
server that fails usually fails the same way again, and the GM already retries what is
retryable.

- **Messages:** the system blocks joined into one `system` message, then the chat.
  Cache flags are ignored: local servers reuse a shared prefix on their own.
- **Structured** (`structured`):
  - `response_format = {"type": "json_schema", "json_schema": {"name", "schema", "strict": true}}`,
    using the same `strict_json_schema` as the other adapters.
  - Lookups go as `tools` (function tools). The adapter loops up to 4 rounds: tool calls
    run through the shared `run_lookup`, and their results go back as `tool` messages.
  - The final text is cleaned before parsing: a `<think>…</think>` block and code fences
    are removed.
  - If the cleaned text doesn't match the schema, the adapter asks once more, within the
    round cap, saying what was wrong. If it still doesn't match: `LLMError` (the GM's
    usual "having trouble").
  - `finish_reason == "length"` raises `LLMCutOffError`.
- **Streaming** (`stream_text`): `stream=True` with `stream_options.include_usage`.
  - Text deltas go to the narrator.
  - A leading `<think>…</think>` is held back and dropped, and a separate `reasoning` /
    `reasoning_content` delta field is ignored.
  - Usage is read from the final chunk when the server sends it, else counted as zero.
- **Usage:** `prompt_tokens` and `completion_tokens`, with nothing cached. Each round
  is billed under its `local/…` name.
- **Effort:** a role's effort is not sent, unless `TALEWEAVER_LOCAL_REASONING_EFFORT` is
  set, in which case that value is sent for every call. *Designer's call:* local servers
  differ in which values they accept, so one setting the admin controls is safer than a
  mapping.
- **Errors:**

  | What happened | Becomes |
  |---|---|
  | connection failure, timeout | `LLMUnavailableError` ("can't be reached", retryable) |
  | 5xx, 429 | `LLMUnavailableError` |
  | 404 (model not pulled) | `LLMError` with a detail naming the model; the player sees the GM's usual trouble line |
  | any other 4xx | `LLMError` |

### 4.4 The router (`adapters/llm/router.py`, `RoutedLLM`)

- Holds a client per available provider, and a default provider.
- Each call goes to `provider_named_by(call.model)`, or to the default provider when the
  name has no known prefix.
- A call for a provider that isn't available raises `LLMError` before anything is sent,
  with a detail saying which setting is missing.
- `provider` is the default provider's name.
- `MeteredLLM` records each usage row's provider from its model name, falling back to the
  client's provider, so a routed call is never recorded under the wrong provider.

`build_llm` builds the router whenever at least one real provider is available. `none`
and `replay` stay as they are (replay is a single client, for tests).

### 4.5 Choosing models

- `LiveSettings` takes the set of available providers. A game's own models are used when
  every one of them belongs to an available provider. Before, they had to belong to the
  default provider.
- `check_model` (used by `SetGameModels` and `SaveModels`) refuses a model whose provider
  isn't available: "local/qwen3:8b is a local model, but no local model server is set up
  (TALEWEAVER_LOCAL_URL)."
- **Pricing:** `cost_of` charges `local/…` models $0, with no warning. Every other unknown
  model is still charged at the dearest known rate.
- **The admin's game page:** the two model fields gain a list of suggestions:
  - the default models
  - every priced model of an available provider
  - every model the local server lists (`GET /v1/models`, with a 3-second timeout; on
    failure the list is just missing)

  *Designer's call:* suggestions, not a fixed select, because a local server's names are
  whatever was pulled.
- **In play: `/model`**, admin-only like `/debug`. It is the way to "test it during play":
  - `/model` shows the game's main and cheap models and the available providers.
  - `/model <main> [cheap]` sets them (cheap defaults to main) through `SetGameModels`,
    audited as today.
  - `/model reset` goes back to the server's models.
  - Argument suggestions list the same models as the admin page.
  - The change applies from the next model call.
- **The admin's settings page** lists each provider and whether it's available ("key
  set", or "URL set"). It shows no keys, and no URL.

### 4.6 Running a local model

- **Dev compose:** an `ollama` service under a new `local` profile:
  - image `ollama/ollama:0.40.21`, pinned
  - an NVIDIA GPU reservation, like ComfyUI's
  - volume `ollama-models:/root/.ollama`
  - port `127.0.0.1:11434`

  With `TALEWEAVER_LOCAL_URL=http://ollama:11434/v1` in `.env`, the api and the workers
  reach it. A model is pulled once with
  `docker compose -f deploy/compose.yml exec ollama ollama pull qwen3:8b`.
- **`docs/deploy.md`** gains "A local model":
  - the profile and the pull
  - naming (`local/…`) and switching with `/model`
  - the GPU shared with ComfyUI
  - which model sizes fit 8 GB
  - that a hosted server can reach a home GPU over Tailscale, as pictures do
- **`.env.example`** lists the four settings.

### 4.7 The bench

`tools/bench.py --provider local --models local/qwen3:8b,local/qwen3:8b` measures a local
model as it does the others. It needs no `--yes-spend`, since local is free, and
`TALEWEAVER_LOCAL_URL` comes from the environment. `docs/bench.md` gets a line on it.

### 4.8 Tests

- **The adapter's wire, over a mock transport:**
  - the request shape
  - structured replies, with a think block, with code fences, and the corrective retry
  - the tool loop and the round cap
  - cut-off
  - streaming with and without usage, and with a think block, including one split
    across chunks
  - the error mapping
- **The router:** routing by prefix, the default provider, an unavailable provider.
  Metering records the routed provider.
- **Settings:** `local` needs models; a default model's provider must be available;
  game models from any available provider.
- **Pricing:** local is $0, and other unknown models are still at the dearest rate.
- **`/model`:** admin-only; show, set, reset, refusals.
- **Confinement:** the `openai` row includes `adapters.llm.local`.
- **The deploy test:** the `ollama` service pins.
- **Opt-in live test** (`TALEWEAVER_LIVE_LOCAL=1` with `TALEWEAVER_LOCAL_URL` and
  `TALEWEAVER_LOCAL_MODEL`): a structured reply, a turn plan, a lookup, a stream.

## 5. Left to the builder

- Module and class names beyond those given here.
- How the admin page fetches the local model list (a small port or a callable injected
  by wiring), within the layer rules.
- Whether the live check uses a 4B or 8B model, depending on what fits next to ComfyUI.
