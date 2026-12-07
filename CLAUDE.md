# CLAUDE.md

TaleWeaver is a hosted tabletop RPG with an AI game master. A Python server hosts many
games (one player each), and players use a browser: the server also serves the web client
(`web/`, React and TypeScript), which talks to it over REST and one WebSocket. The GM
runs on Anthropic or OpenAI models with the server's key. It is the rebuilt successor of
InfinityRoll (`~/Documents/projects/InfinityRoll`), which is a source of concepts only:
don't copy its code.

- Spec: `docs/superpowers/specs/2026-11-26-taleweaver-design.md` (the authority)
- Plans: `docs/superpowers/plans/`, one per milestone (spec Section 16)

## Secrets

- `.env` holds real secrets. It is git-ignored and must never be committed, printed or
  pasted into output. `.env.example` is the committed template.
- Settings are `SecretStr`, and errors name settings, never their values.
- **Never read InfinityRoll's `config.yml` files**, which hold real API keys. When looking
  at InfinityRoll, read only `src/`, `tests/` and `docs/`, and never search its root
  recursively.

## Commands

```bash
uv sync                                       # install everything, dev tools included
uv run pytest -q                              # the whole gate: tests, Postgres, ruff, mypy, contracts
uv run pytest -q -m "not docker and not slow" # quick loop: no containers, no mypy
uv run ruff format && uv run ruff check --fix # tidy before committing
docker compose -f deploy/compose.yml up -d --build   # dev stack: db + api + web on localhost:8000
docker compose -f deploy/compose.yml --profile images up -d --build  # + ComfyUI and the picture worker (NVIDIA GPU)
(cd web && npm ci && npx playwright install chromium)  # the web client's tools (Node 22)
npm --prefix web run dev                             # live-reload web client on :5173, API proxied to :8000
npm --prefix web test                                # web unit tests alone (vitest)
uv run python tools/gen_web_protocol.py              # regenerate web/src/protocol/generated.ts
```

- Tests never call a real model. The opt-in smoke test against Anthropic costs a fraction of
  a cent: export the key in your own shell (never write it into a file the assistant reads)
  and run `TALEWEAVER_LIVE_ANTHROPIC=1 uv run pytest -m live`. The OpenAI one works the same
  way with `TALEWEAVER_OPENAI_API_KEY` and `TALEWEAVER_LIVE_OPENAI=1`.
- Pictures come from ComfyUI (`TALEWEAVER_IMAGES_URL`; empty means off). Tests use a fake
  generator. The opt-in live test needs a running ComfyUI and costs nothing:
  `TALEWEAVER_LIVE_COMFYUI=1 TALEWEAVER_IMAGES_URL=http://localhost:8188 uv run pytest -m live`.
  Workers can be split by job kind (`taleweaver-worker --kinds picture`).
- `docker` tests start `pgvector/pgvector:pg17` through testcontainers, so Docker must be
  running.
- Always finish with the full `uv run pytest -q`. Running only `packages/` skips the
  workspace tests in `tests/`, which include the architecture and tooling gates.
- Ruff excludes `docs/`, because it would otherwise reformat code blocks in the plans.
- The gate runs the web client's typecheck, unit tests, build and Playwright journeys
  (`tests/test_web.py`), so it needs `npm ci` and Playwright's Chromium in `web/`. The
  journeys start `tests/web_e2e_server.py`: in-memory storage and a scripted GM.
- The TypeScript wire types are generated from the protocol package; a test fails when
  `generated.ts` is stale.

## Packages

| Package (distribution) | Import name | May depend on |
|---|---|---|
| `taleweaver-protocol` | `taleweaver_protocol` | pydantic only: wire messages and view models |
| `taleweaver-engine` | `taleweaver_engine` | pydantic only: pure rules, no I/O |
| `taleweaver-server` | `taleweaver_server` | protocol, engine, FastAPI, SQLAlchemy, … |

The web client (`web/`, npm `taleweaver-web`) is not a Python package: it uses only the
generated wire types, never engine or server code. All of them share one version and are
released together.

## Architecture rules

These are enforced by `tests/test_architecture.py`.

- **Server layers:** `domain ← application ← adapters ← entrypoints`. Each imports only
  layers to its left. The contracts live in `pyproject.toml` (`[tool.importlinter]`).
- **Confinement:** `tests/confinement.py` `RULES` says which modules may import which
  library, for example `random` only in `taleweaver_engine.dice`, `sqlalchemy` only in
  `taleweaver_server.adapters.db`, and `fastapi` only in `entrypoints`. Add rows there,
  never exceptions elsewhere. Code outside `adapters.db` that needs a database type
  imports it from the adapter (for example `adapters.db.engine.AsyncEngine`).
- **Composition root:** `entrypoints` wires adapters into use cases. Collaborators go on
  `app.state` or into constructors, never into module globals. Tests build the same graph
  with fakes.
- **Migrations:** Alembic, in `taleweaver_server/adapters/db/migrations`. `migrate(url)`
  is synchronous, so wrap it in `asyncio.to_thread` from async code. Downgrades never
  drop data casually.
