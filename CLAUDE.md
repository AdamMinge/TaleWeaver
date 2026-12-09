# CLAUDE.md

TaleWeaver is a hosted tabletop RPG with an AI game master.

- **Server:** Python. It hosts many games, one player each.
- **Client:** players use a browser. The server also serves the web client (`web/`, React
  and TypeScript), which talks to it over REST and one WebSocket.
- **GM:** runs on Anthropic or OpenAI models with the server's key, or on a local model
  (Ollama or any OpenAI-compatible server, named `local/<name>`). Every provider set up
  can be picked per game (the admin's game page, or `/model` in play). A strict rules
  engine settles every roll, and the model only plans and narrates.
- **Pictures:** an optional local ComfyUI (SDXL) draws them, each pack in its own style.

## Secrets

- `.env` holds real secrets. It is git-ignored and must never be committed, printed or
  pasted into output. `.env.example` is the committed template.
- Settings are `SecretStr`, and errors name settings, never their values.

## Docs

| What | Where |
|---|---|
| Running a server, updates, backups, the GPU over Tailscale | `docs/deploy.md` (`tests/test_deploy.py` reads it) |
| Comparing models on cost, speed and reliability | `docs/bench.md` (`tools/bench.py`) |
| Running a local model (Ollama), its context size and GPU sharing | "A local model" in `docs/deploy.md` |
| README screenshots and the banner | `docs/screenshots/`, `docs/assets/` |

The tests are the record of how the game behaves. When a rule and a test disagree, read
the test and its docstring first.

## Commands

```bash
uv sync                                       # install everything, dev tools included
uv run pytest -q                              # the whole gate: tests, Postgres, ruff, mypy, contracts, web
uv run pytest -q -m "not docker and not slow" # quick loop: no containers, no mypy
uv run ruff format && uv run ruff check --fix # tidy before committing
docker compose -f deploy/compose.yml up -d --build   # dev stack: db + api + worker + web on localhost:8000
docker compose -f deploy/compose.yml --profile images up -d --build  # + ComfyUI and the picture worker (NVIDIA GPU)
docker compose -f deploy/compose.yml --profile local up -d --build   # + Ollama, a local model for the GM (pulls qwen3:4b on its first start)
docker compose -f deploy/compose.yml --profile images --profile local down  # stop everything (volumes stay)
(cd web && npm ci && npx playwright install chromium)  # the web client's tools (Node 22)
npm --prefix web run dev                             # live-reload web client on :5173, API proxied to :8000
npm --prefix web test                                # web unit tests alone (vitest)
uv run python tools/gen_web_protocol.py              # regenerate web/src/protocol/generated.ts
```

## Testing

- **Always finish with the full `uv run pytest -q`.** Running only `packages/` skips the
  workspace tests in `tests/`, which include the architecture, tooling and web gates.
- **No real models in tests.** Tests use `ReplayLLM` and `FakeImageGenerator`. Opt-in live
  tests are marked `live`:
  - **Anthropic** costs a fraction of a cent. Export the key in your own shell (never
    write it into a file the assistant reads), then run
    `TALEWEAVER_LIVE_ANTHROPIC=1 uv run pytest -m live`.
  - **OpenAI** works the same way, with `TALEWEAVER_OPENAI_API_KEY` and
    `TALEWEAVER_LIVE_OPENAI=1`.
  - **A local model** costs nothing:
    `TALEWEAVER_LIVE_LOCAL=1 TALEWEAVER_LOCAL_URL=http://localhost:11434/v1 TALEWEAVER_LOCAL_MODEL=local/qwen3:4b uv run pytest -m live`.
    Live tests read their variables while collecting: the suite's `isolated_env` fixture
    removes every `TALEWEAVER_*` variable before a test runs.
  - **ComfyUI** costs nothing:
    `TALEWEAVER_LIVE_COMFYUI=1 TALEWEAVER_IMAGES_URL=http://localhost:8188 uv run pytest -m live`.
- **Docker must be running.** `docker` tests start `pgvector/pgvector:pg17` through
  testcontainers.
- **The web gate.** `tests/test_web.py` runs the client's typecheck, unit tests, build and
  Playwright journeys (`web/e2e/journeys.spec.ts`). It needs `npm ci` and Playwright's
  Chromium in `web/`. The journeys start `tests/web_e2e_server.py`, which has:
  - in-memory storage
  - a scripted GM, whose replies are used in order
  - a fake picture worker

  Journey screenshots land in `web/test-results/`.
- **Generated wire types.** The TypeScript wire types are generated from the protocol
  package, and a test fails when `generated.ts` is stale.
- **The protocol version.** It lives in `taleweaver_protocol/version.py` and is pinned in
  several tests. When you bump it, update all of them: protocol, `tests/`, and
  `web/src/play/connection.test.ts`.
- **The admin route table.** It is pinned in `packages/server/tests/test_admin_web.py`
  (`ADMIN_ROUTES`). A new admin route goes there too.

## Layout

```
packages/protocol/   taleweaver_protocol: wire messages and view models (pydantic only)
packages/engine/     taleweaver_engine: pure rules (dice, checks, combat, economy, levelling, packs)
packages/server/     taleweaver_server: domain ← application ← adapters ← entrypoints
  application/brain/      the GM: decide → resolve → narrate → record, plus memory and recaps
  application/pictures/   picture keys, prompts, the picture job and the admin's batches
  adapters/               db (SQLAlchemy, Alembic), llm, embeddings, images (ComfyUI), packs
  entrypoints/            api (REST + WebSocket), admin (Jinja + Tabler), serve, worker, wiring
  builtin_packs/          the packs installed at start-up (pack.yml with an `art` style, entries)
  sandbox_scenarios/      test-mode scenarios (/test): fights, shop, gear, level-up, camp
web/                 the browser client: pages/, play/ (reducer, socket), screens/, ui/
deploy/              compose files (dev, prod with Caddy, smoke), Dockerfiles, backup/restore
tools/               protocol generator, model bench, InfinityRoll pack converter
docs/                deploy.md (running a server), bench.md (the model bench), README screenshots
tests/               workspace gates: architecture, confinement, combat parity, golden fights, web, smoke
```

## Packages

| Package (distribution) | Import name | May depend on |
|---|---|---|
| `taleweaver-protocol` | `taleweaver_protocol` | pydantic only: wire messages and view models |
| `taleweaver-engine` | `taleweaver_engine` | pydantic only: pure rules, no I/O |
| `taleweaver-server` | `taleweaver_server` | protocol, engine, FastAPI, SQLAlchemy, … |

The web client (`web/`, npm `taleweaver-web`) is not a Python package. It uses only the
generated wire types, never engine or server code. All of them share one version and are
released together.

## Architecture rules

`tests/test_architecture.py` enforces these.

- **Server layers:** `domain ← application ← adapters ← entrypoints`. Each layer imports
  only the layers to its left. The contracts live in `pyproject.toml`
  (`[tool.importlinter]`).
- **Confinement:** `tests/confinement.py` `RULES` says which modules may import which
  library. Examples:
  - `random` only in `taleweaver_engine.dice`
  - `sqlalchemy` only in `taleweaver_server.adapters.db`
  - `httpx` and `PIL` only in `adapters.images`
  - `fastapi` only in `entrypoints`

  Add rows there, never exceptions elsewhere. Code outside `adapters.db` that needs a
  database type imports it from the adapter (for example
  `adapters.db.engine.AsyncEngine`).
- **Composition root:** `entrypoints` wires adapters into use cases. Collaborators go on
  `app.state` or into constructors, never into module globals. Tests build the same graph
  with fakes.
- **Migrations:** Alembic, in `taleweaver_server/adapters/db/migrations`. `migrate(url)`
  is synchronous, so wrap it in `asyncio.to_thread` from async code. Downgrades never
  drop data casually.

## Models in brief

- **Names say the provider:** `claude-…`, `gpt-…`, or `local/<name>` for a model on the
  local server (`domain.llm.provider_named_by`). `adapters/llm/router.py` sends each call
  to its model's provider, among those set up: a key, or `TALEWEAVER_LOCAL_URL`.
  `TALEWEAVER_LLM_PROVIDER` is only the default.
- **Offered models:** `application/model_choices.py` lists the server's own two, the
  priced models of the providers set up, and the models pulled into the local server.
  The admin picks from that list (Settings, a game's page, `/model`), and nothing else
  is saved: a new cloud model is offered once an admin gives it a price.
- **Local models** go through `adapters/llm/local.py` (Chat Completions), cost $0, and
  need a context of at least 16K: Ollama's default (4096) silently cuts the GM's prompts,
  so the compose file sets `OLLAMA_CONTEXT_LENGTH`. See "A local model" in
  `docs/deploy.md`.

## Pictures in brief

- **Switching them on:** `TALEWEAVER_IMAGES_URL` (empty means off, and the client shows
  sigils).
- **Pictures are made on demand.** A `picture` job runs in a worker
  (`taleweaver-worker --kinds picture`), and the API answers `202` with `Retry-After`
  until the picture exists.
- **Keys:** each picture is keyed by what it shows (pack or game scope, kind, subject).
  Once made, it stays the same until an admin remakes it.
- **Style:** a pack's `art:` section in `pack.yml` sets one style, and the things to
  avoid, for everything in it.
- **The admin's controls:** per-pack batches (make missing, remake older, retry, stop) and
  one-off remakes.
- **A remote GPU:** a hosted server can reach a home GPU through Tailscale. See
  "Pictures" in `docs/deploy.md`.

## Conventions

- **Git:** work on a branch, never straight on `main`. There is no remote, so merge
  locally.
- **Admin templates:** Jinja macros that need `session` are imported `with context`.
