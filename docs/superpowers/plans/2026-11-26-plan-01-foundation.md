# Plan 1: Foundation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A uv workspace with the four TaleWeaver packages and their enforced
boundaries. It includes a server that migrates Postgres (with pgvector) and answers a
health check, a client command that checks a server's protocol compatibility, a
Docker Compose dev stack, and one test command that is the whole quality gate.

**Architecture:** Milestone 1 of the spec's build order (Section 16).
- The packages are `protocol`, `engine`, `server` and `client` under `packages/`.
- import-linter enforces the server layers `domain ← application ← adapters ← entrypoints`
  and the package independence rules. An AST test confines `random`, `anthropic`,
  `openai`, `sqlalchemy`, `alembic`, `fastapi` and `textual` to their allowed modules.
- `uv run pytest` runs everything: unit tests, Postgres tests in testcontainers, ruff,
  mypy strict and import-linter.

**Tech Stack:** Python ≥3.12, uv workspace (`uv_build` backend), pydantic 2,
pydantic-settings, FastAPI, uvicorn, SQLAlchemy 2 (asyncio) with asyncpg, Alembic, httpx,
pytest with pytest-asyncio, testcontainers, ruff, mypy, import-linter, and the Postgres
image `pgvector/pgvector:pg17`.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md` (Sections 6, 10, 11,
14 and 15 apply here).

## Global Constraints

- `requires-python = ">=3.12"`. The `.python-version` file is `3.12`, so development
  runs on the floor version.
- **Distribution names and versions:**
  - `taleweaver-protocol`, `taleweaver-engine`, `taleweaver-server`, and `taleweaver`
    (the client, the name players install).
  - Import names are `taleweaver_protocol`, `taleweaver_engine`, `taleweaver_server` and
    `taleweaver_client`.
  - All four share one version, starting at `0.1.0`. They are released together.
- **Dependency direction:**
  - The client depends only on `taleweaver-protocol` and third-party libraries.
  - `protocol` and `engine` depend on no other TaleWeaver package.
  - `server` depends on `protocol` and `engine`.
- **Secrets:**
  - API keys and the token secret come only from the environment or `.env`.
  - `.env` is git-ignored, and `.env.example` is the committed template.
  - An error message must never contain a secret's value.
- **Never read InfinityRoll's `config.yml` files.** They hold real API keys. When looking
  at InfinityRoll, read only `src/`, `tests/` and `docs/`.
- **Database URLs** use the `postgresql+asyncpg://` scheme.
- **Code quality:** mypy strict covers every `packages/*/src`, and ruff has a line length
  of 100.
- **Pytest markers:** `docker` marks tests that start containers, and `slow` marks the
  mypy run. `uv run pytest -m "not docker and not slow"` is the quick loop.
- **Commit messages** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Weak secrets in production:** with `TALEWEAVER_ENVIRONMENT=prod` and a short or
   placeholder token secret (`change-me`), the server refuses to start. The error names
   the setting but never prints its value (Task 3).
2. **Database down:** when Postgres is unreachable, `/api/v1/health` answers 503 with
   `database: "unavailable"` within a few seconds instead of hanging or giving a 500
   (Task 4).
3. **Migrations on an existing database:** a restart re-runs migrations, and running
   them twice is a no-op, not an error (Task 3).
4. **A newer server speaking protocol 2.x to a 1.x client:** the client says so clearly,
   tells the player to update, and exits non-zero (Task 5).
5. **Server URLs typed sloppily:** `example.com/`, ` http://localhost:8000/ ` or a URL
   with a trailing path slash all work. A bare host defaults to `https://` (Task 5).

---

## File Structure

```
pyproject.toml                       virtual workspace root: members, dev group, tool config
.python-version  .gitignore  .env.example  README.md  CLAUDE.md
packages/protocol/pyproject.toml
packages/protocol/src/taleweaver_protocol/__init__.py    __version__, re-exports
packages/protocol/src/taleweaver_protocol/version.py     PROTOCOL_VERSION, is_compatible
packages/protocol/src/taleweaver_protocol/health.py      HealthResponse
packages/protocol/src/taleweaver_protocol/py.typed
packages/protocol/tests/test_version.py  test_health.py
packages/engine/pyproject.toml
packages/engine/src/taleweaver_engine/__init__.py  py.typed
packages/server/pyproject.toml
packages/server/src/taleweaver_server/__init__.py  py.typed
packages/server/src/taleweaver_server/config.py                     Settings, load_settings, SettingsError
packages/server/src/taleweaver_server/{domain,application,adapters,entrypoints}/__init__.py
packages/server/src/taleweaver_server/adapters/db/__init__.py
packages/server/src/taleweaver_server/adapters/db/engine.py         create_db_engine, database_ok
packages/server/src/taleweaver_server/adapters/db/migrate.py        migrate
packages/server/src/taleweaver_server/adapters/db/migrations/       alembic env.py, script.py.mako, versions/0001_extensions.py
packages/server/src/taleweaver_server/entrypoints/api/__init__.py
packages/server/src/taleweaver_server/entrypoints/api/app.py        create_app
packages/server/src/taleweaver_server/entrypoints/api/health.py     the health router
packages/server/src/taleweaver_server/entrypoints/serve.py          main(): migrate, then uvicorn
packages/server/tests/conftest.py  test_config.py  test_migrate.py  test_health.py
packages/client/pyproject.toml
packages/client/src/taleweaver_client/__init__.py  py.typed
packages/client/src/taleweaver_client/server_check.py   normalize_server_url, check_server, ServerCheck
packages/client/src/taleweaver_client/cli.py            main(argv) -> int
packages/client/tests/test_server_check.py  test_cli.py
tests/test_packages.py  test_architecture.py  test_tooling.py
tests/confinement.py                 the AST import scanner used by test_architecture
deploy/server.Dockerfile  deploy/compose.yml
.github/workflows/ci.yml
```

Tests live next to their package (`packages/<p>/tests/`), with no `__init__.py` files,
and pytest uses `--import-mode=importlib`. Workspace-wide tests live in `tests/`.

---

### Task 1: Workspace, packages and the protocol version

**Files:**
- Create: the root `pyproject.toml`, `.python-version`, `.gitignore`, `.env.example`,
  the four `packages/*/pyproject.toml`, each package's `__init__.py` and `py.typed`, and
  `packages/protocol/src/taleweaver_protocol/version.py`
- Test: `tests/test_packages.py`, `packages/protocol/tests/test_version.py`

**Interfaces:**
- Produces:
  - `taleweaver_<pkg>.__version__: str` in each package, read with
    `importlib.metadata.version(<distribution name>)`.
  - `taleweaver_protocol.PROTOCOL_VERSION: Final[str] = "1.0"`
  - `taleweaver_protocol.is_compatible(client: str, server: str) -> bool`: true when the
    major parts are equal. A malformed version raises `ValueError`.

- [ ] **Step 1: Create the workspace configuration**

Root `pyproject.toml`:
- A `[project]` named `taleweaver-workspace` (not published) whose dependencies are the
  four packages, each mapped with `{ workspace = true }` in `[tool.uv.sources]`.
- `[tool.uv.workspace] members = ["packages/*"]`.
- A `[dependency-groups] dev` group: `pytest>=8.3`, `pytest-asyncio>=0.25`,
  `testcontainers[postgres]>=4.9`, `ruff>=0.8`, `mypy>=1.13`, `import-linter>=2.1`.
- `[tool.pytest.ini_options]`:
  - `addopts = "--import-mode=importlib"`
  - `testpaths = ["tests", "packages"]`
  - `asyncio_mode = "auto"`
  - `markers`: `docker` and `slow`

Each package's `pyproject.toml`:
- `build-system` is `uv_build`, and `version = "0.1.0"`.
- Third-party dependencies:
  - `protocol`: `pydantic>=2.10`
  - `engine`: `pydantic>=2.10`
  - `server`: `fastapi>=0.115`, `uvicorn[standard]>=0.32`,
    `sqlalchemy[asyncio]>=2.0.36`, `asyncpg>=0.30`, `alembic>=1.14`,
    `pydantic-settings>=2.6`
  - `client`: `httpx>=0.28`
- TaleWeaver dependencies follow the Global Constraints: the server depends on
  `taleweaver-protocol` and `taleweaver-engine`, and the client on `taleweaver-protocol`.
- Scripts: `taleweaver = "taleweaver_client.cli:main"` in the client and
  `taleweaver-server = "taleweaver_server.entrypoints.serve:main"` in the server.

`.gitignore` covers `.env`, `.venv/`, `__pycache__/`, `.mypy_cache/`, `.ruff_cache/`,
`.pytest_cache/`, `dist/` and `.import_linter_cache/`. `.env.example` lists every
`TALEWEAVER_*` setting from Task 3, with placeholder values.

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_packages.py
import taleweaver_client, taleweaver_engine, taleweaver_protocol, taleweaver_server

def test_packages_share_one_version():
    versions = {m.__version__ for m in
                (taleweaver_protocol, taleweaver_engine, taleweaver_server, taleweaver_client)}
    assert versions == {"0.1.0"}
```

```python
# packages/protocol/tests/test_version.py
import pytest
from taleweaver_protocol import PROTOCOL_VERSION, is_compatible

def test_current_version():
    assert PROTOCOL_VERSION == "1.0"

@pytest.mark.parametrize(("client", "server", "ok"), [
    ("1.0", "1.0", True), ("1.0", "1.7", True), ("1.4", "1.0", True),
    ("1.0", "2.0", False), ("2.1", "1.9", False),
])
def test_same_major_is_compatible(client, server, ok):
    assert is_compatible(client, server) is ok

@pytest.mark.parametrize("bad", ["", "1", "x.0", "1.0.0", "1.x"])
def test_malformed_version_raises(bad):
    with pytest.raises(ValueError):
        is_compatible(bad, "1.0")
```

- [ ] **Step 3: Run `uv sync` and then the tests, and check that they fail**

Run: `uv sync && uv run pytest tests/test_packages.py packages/protocol -q`
Expected: FAIL with an `ImportError` (no `__version__` or `is_compatible` yet).

- [ ] **Step 4: Implement the package `__init__`s and `version.py`**

Version strings are exactly `MAJOR.MINOR`, with both parts being decimal integers.

- [ ] **Step 5: Run the tests and check that they pass**

Run: `uv run pytest tests/test_packages.py packages/protocol -q`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "build: uv workspace with protocol, engine, server and client packages"
```

---

### Task 2: Quality gates (ruff, mypy, import-linter, confinement)

**Files:**
- Modify: the root `pyproject.toml` (add `[tool.ruff]`, `[tool.mypy]` and `[tool.importlinter]`)
- Create: `tests/confinement.py`
- Create: the empty layer packages
  `packages/server/src/taleweaver_server/{domain,application,adapters,entrypoints}/__init__.py`
- Test: `tests/test_architecture.py`, `tests/test_tooling.py`

**Interfaces:**
- Produces:
  - `confinement.violations(src_roots: Sequence[Path], rules: Mapping[str, Sequence[str]]) -> list[str]`:
    for each Python file under the roots it returns
    `"<module> imports <name> (allowed only in <prefixes>)"`.
  - A module is allowed when its dotted name equals an allowed prefix or starts with
    `prefix + "."`.
  - An import matches a rule when the imported top-level name equals the rule's key.
  - It parses with `ast` and covers both `import x` and `from x import y`. Relative
    imports are never third-party, so they're skipped.
  - `confinement.RULES`: the table below. Later plans add rows here and nowhere else.

```python
RULES = {
    "random":     ["taleweaver_engine.dice"],
    "anthropic":  ["taleweaver_server.adapters.llm.anthropic"],
    "openai":     ["taleweaver_server.adapters.llm.openai"],
    "sqlalchemy": ["taleweaver_server.adapters.db"],
    "alembic":    ["taleweaver_server.adapters.db"],
    "asyncpg":    ["taleweaver_server.adapters.db"],
    "fastapi":    ["taleweaver_server.entrypoints"],
    "uvicorn":    ["taleweaver_server.entrypoints"],
    "textual":    ["taleweaver_client"],
}
```

- [ ] **Step 1: Add the tool configuration**

- **ruff:** `line-length = 100`, `target-version = "py312"`. Lint selects `E, F, W, I,
  B, UP, SIM, RUF, PL, N` and ignores `PLR2004` in tests.
- **mypy:** `strict = true`, `files = ["packages/protocol/src", "packages/engine/src",
  "packages/server/src", "packages/client/src"]`, `plugins = ["pydantic.mypy"]`.
- **import-linter:** `root_packages` holds all four import names, with
  `include_external_packages = true`. Contracts:
  1. **layers:** `taleweaver_server.entrypoints`, `taleweaver_server.adapters`,
     `taleweaver_server.application`, `taleweaver_server.domain`.
  2. **forbidden:** `taleweaver_client` may not import `taleweaver_server` or
     `taleweaver_engine`.
  3. **forbidden:** `taleweaver_protocol` may not import `taleweaver_engine`,
     `taleweaver_server` or `taleweaver_client`.
  4. **forbidden:** `taleweaver_engine` may not import `taleweaver_protocol`,
     `taleweaver_server`, `taleweaver_client`, `fastapi`, `sqlalchemy` or `httpx`.
  5. **forbidden:** `taleweaver_server.domain` and `taleweaver_server.application` may
     not import `fastapi`, `sqlalchemy`, `alembic` or `httpx`.

- [ ] **Step 2: Write the failing tests**

```python
# tests/test_architecture.py
import subprocess
from pathlib import Path
from confinement import RULES, violations   # importable via pytest's pythonpath = ["tests"]

ROOT = Path(__file__).resolve().parents[1]
SRC = sorted(ROOT.glob("packages/*/src"))

def test_import_contracts_hold():
    r = subprocess.run(["lint-imports"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

def test_project_respects_confinement():
    assert violations(SRC, RULES) == []

def test_confinement_catches_a_planted_import(tmp_path):
    pkg = tmp_path / "taleweaver_server" / "domain"
    pkg.mkdir(parents=True)
    (pkg / "bad.py").write_text("from sqlalchemy import select\nimport random\n")
    found = violations([tmp_path], RULES)
    assert len(found) == 2
    assert any("taleweaver_server.domain.bad imports sqlalchemy" in v for v in found)

def test_confinement_allows_the_owner(tmp_path):
    pkg = tmp_path / "taleweaver_engine"
    pkg.mkdir()
    (pkg / "dice.py").write_text("import random\n")
    assert violations([tmp_path], RULES) == []
```

To make `confinement` importable, add `pythonpath = ["tests"]` to the pytest options.

```python
# tests/test_tooling.py
import subprocess, pytest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def run(*cmd: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)

def test_ruff_lint_is_clean():
    r = run("ruff", "check"); assert r.returncode == 0, r.stdout

def test_ruff_format_is_clean():
    r = run("ruff", "format", "--check"); assert r.returncode == 0, r.stdout

@pytest.mark.slow
def test_mypy_strict_is_clean():
    r = run("mypy"); assert r.returncode == 0, r.stdout
```

- [ ] **Step 3: Run the tests and check that they fail**

Run: `uv run pytest tests/test_architecture.py -q`
Expected: FAIL with `ModuleNotFoundError: confinement`.

- [ ] **Step 4: Implement `tests/confinement.py`**

Derive a file's module name from its path relative to the src root. Drop the trailing
`__init__` from the name.

- [ ] **Step 5: Run the whole suite and check that it passes**

Run: `uv run pytest -q`
Expected: PASS. Ruff, mypy and lint-imports are clean. Fix any lint the Task 1 files
trigger in this step.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "test: architecture contracts, import confinement and tooling gates"
```

---

### Task 3: Server settings, database engine and migrations

**Files:**
- Create: `packages/server/src/taleweaver_server/config.py`
- Create: `packages/server/src/taleweaver_server/adapters/db/{__init__,engine,migrate}.py`
- Create: `packages/server/src/taleweaver_server/adapters/db/migrations/{env.py,script.py.mako,versions/0001_extensions.py}`
- Create: `deploy/compose.yml` (the `db` service only for now)
- Test: `packages/server/tests/{conftest,test_config,test_migrate}.py`

**Interfaces:**
- Produces:
  - `config.Settings(BaseSettings)`, with env prefix `TALEWEAVER_`,
    `env_file=".env"` and extra env vars ignored. Fields:
    - `environment: Literal["dev", "test", "prod"] = "dev"`
    - `database_url: str` (required)
    - `token_secret: SecretStr` (required)
    - `anthropic_api_key: SecretStr | None = None`
    - `openai_api_key: SecretStr | None = None`
    - `host: str = "0.0.0.0"`
    - `port: int = 8000`
  - `config.SettingsError(Exception)`
  - `config.load_settings(**overrides: Any) -> Settings`: constructs the settings and,
    when `environment == "prod"`, runs `check_production(settings)`. A pydantic
    `ValidationError` or a failed check becomes a `SettingsError`, whose message names
    the fields, never their values.
  - `config.check_production(settings: Settings) -> None`: raises `SettingsError` if
    `token_secret` is shorter than 32 characters or, ignoring case, is one of
    `{"change-me", "changeme", "secret", "dev"}`.
  - `adapters.db.engine.create_db_engine(url: str) -> AsyncEngine`: uses
    `pool_pre_ping=True` and passes `connect_args={"timeout": 3}` to asyncpg.
  - `adapters.db.engine.database_ok(engine: AsyncEngine, timeout: float = 3.0) -> Awaitable[bool]`:
    runs `SELECT 1`. Any exception or a timeout gives `False`.
  - `adapters.db.migrate.migrate(database_url: str) -> None`: a synchronous Alembic
    `upgrade head`. It builds the config in code, with `script_location` set to the
    package's `migrations` folder, so no `alembic.ini` ships in the wheel.
  - Migration `0001_extensions`: `CREATE EXTENSION IF NOT EXISTS vector`. Its downgrade
    is a no-op (the spec forbids casual `DROP`s; schema tables arrive in Plan 3).
  - Test fixture `pg_url` (session scope, in `packages/server/tests/conftest.py`): starts
    `PostgresContainer("pgvector/pgvector:pg17", driver="asyncpg")` and yields its URL.
  - Autouse fixture `isolated_env` (same conftest) deletes every `TALEWEAVER_*`
    environment variable and `chdir`s to `tmp_path`. A developer's real `.env` can then
    never leak into tests, for example by turning on `prod`.

- [ ] **Step 1: Write the failing config tests**

```python
# packages/server/tests/test_config.py
import pytest
from taleweaver_server.config import SettingsError, load_settings

BASE = dict(database_url="postgresql+asyncpg://u:p@h/db")

def test_dev_accepts_a_placeholder_secret():
    s = load_settings(**BASE, token_secret="change-me")
    assert s.environment == "dev"

@pytest.mark.parametrize("secret", ["change-me", "CHANGE-ME", "short"])
def test_prod_refuses_weak_token_secret_without_echoing_it(secret):
    with pytest.raises(SettingsError) as e:
        load_settings(**BASE, environment="prod", token_secret=secret)
    assert "token_secret" in str(e.value)
    assert secret not in str(e.value)

def test_prod_accepts_a_strong_secret():
    load_settings(**BASE, environment="prod", token_secret="x" * 40)

def test_missing_required_setting_is_a_settings_error(monkeypatch):
    monkeypatch.delenv("TALEWEAVER_DATABASE_URL", raising=False)
    with pytest.raises(SettingsError, match="database_url"):
        load_settings(token_secret="x" * 40, _env_file=None)

def test_reads_prefixed_environment(monkeypatch):
    monkeypatch.setenv("TALEWEAVER_DATABASE_URL", BASE["database_url"])
    monkeypatch.setenv("TALEWEAVER_TOKEN_SECRET", "y" * 40)
    monkeypatch.setenv("TALEWEAVER_PORT", "9000")
    assert load_settings(_env_file=None).port == 9000
```

- [ ] **Step 2: Run the tests and check that they fail**

Run: `uv run pytest packages/server/tests/test_config.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement `config.py`**

- [ ] **Step 4: Run the tests and check that they pass**

Run: `uv run pytest packages/server/tests/test_config.py -q`
Expected: PASS

- [ ] **Step 5: Write the failing migration tests**

```python
# packages/server/tests/test_migrate.py
import asyncio
import pytest
from sqlalchemy import text
from taleweaver_server.adapters.db.engine import create_db_engine, database_ok
from taleweaver_server.adapters.db.migrate import migrate

pytestmark = pytest.mark.docker

async def test_migrate_enables_pgvector(pg_url):
    await asyncio.to_thread(migrate, pg_url)   # Alembic's async env.py calls asyncio.run
    engine = create_db_engine(pg_url)
    async with engine.connect() as c:
        ext = await c.scalar(text("select extname from pg_extension where extname='vector'"))
    await engine.dispose()
    assert ext == "vector"

def test_migrate_twice_is_a_no_op(pg_url):
    migrate(pg_url)
    migrate(pg_url)

async def test_database_ok_true_when_up(pg_url):
    engine = create_db_engine(pg_url)
    assert await database_ok(engine) is True
    await engine.dispose()

async def test_database_ok_false_when_unreachable():
    engine = create_db_engine("postgresql+asyncpg://u:p@127.0.0.1:1/none")
    assert await database_ok(engine, timeout=2) is False
    await engine.dispose()
```

`migrate()` is synchronous on purpose, because Alembic's async `env.py` calls
`asyncio.run`. Async callers wrap it in `asyncio.to_thread`, as above.

- [ ] **Step 6: Run the tests and check that they fail**

Run: `uv run pytest packages/server/tests/test_migrate.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 7: Implement `engine.py`, `migrate.py`, the Alembic `env.py` (async template) and `0001_extensions.py`**

Add the `db` service to `deploy/compose.yml`:
- image `pgvector/pgvector:pg17`
- a named volume `pgdata`
- a `pg_isready` healthcheck
- credentials from `../.env`
- the port bound to `127.0.0.1:5432`

- [ ] **Step 8: Run the tests and check that they pass**

Run: `uv run pytest packages/server -q`
Expected: PASS (Docker must be running).

- [ ] **Step 9: Commit**

```bash
git add -A && git commit -m "feat(server): settings with a production guard, async engine and migrations"
```

---

### Task 4: The API app, health check and server entrypoint

**Files:**
- Create: `packages/protocol/src/taleweaver_protocol/health.py`
- Create: `packages/server/src/taleweaver_server/entrypoints/api/{__init__,app,health}.py`
- Create: `packages/server/src/taleweaver_server/entrypoints/serve.py`
- Create: `deploy/server.Dockerfile`
- Modify: `deploy/compose.yml` (add the `api` service)
- Test: `packages/protocol/tests/test_health.py`, `packages/server/tests/test_health.py`

**Interfaces:**
- Consumes: `Settings`, `create_db_engine`, `database_ok` and `migrate` (Task 3), and
  `PROTOCOL_VERSION` (Task 1).
- Produces:
  - `taleweaver_protocol.HealthResponse(BaseModel)`, frozen, with fields:
    - `status: Literal["ok", "degraded"]`
    - `server_version: str`
    - `protocol_version: str`
    - `database: Literal["ok", "unavailable"]`
  - `entrypoints.api.app.create_app(settings: Settings, engine: AsyncEngine) -> FastAPI`:
    the only place routers are mounted. It stores collaborators on `app.state`, never in
    module globals.
  - `GET /api/v1/health` returns a `HealthResponse`: 200 with `status="ok"` when the
    database is reachable, and 503 with `status="degraded"` and
    `database="unavailable"` when it isn't.
  - `entrypoints.serve.main() -> None` does three things in order:
    1. `load_settings()`. On a `SettingsError` it prints the message to stderr and exits
       with code 2.
    2. `migrate(settings.database_url)`
    3. `uvicorn.run(create_app(...), host=settings.host, port=settings.port)`

- [ ] **Step 1: Write the failing tests**

```python
# packages/protocol/tests/test_health.py
from taleweaver_protocol import HealthResponse

def test_health_round_trips_through_json():
    h = HealthResponse(status="ok", server_version="0.1.0", protocol_version="1.0", database="ok")
    assert HealthResponse.model_validate_json(h.model_dump_json()) == h
```

```python
# packages/server/tests/test_health.py
import httpx, pytest
from taleweaver_protocol import PROTOCOL_VERSION, HealthResponse
from taleweaver_server import __version__
from taleweaver_server.adapters.db.engine import create_db_engine
from taleweaver_server.config import load_settings
from taleweaver_server.entrypoints.api.app import create_app

async def get_health(url: str) -> httpx.Response:
    engine = create_db_engine(url)
    app = create_app(load_settings(database_url=url, token_secret="t" * 40), engine)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/api/v1/health")
    await engine.dispose()
    return r

@pytest.mark.docker
async def test_health_ok_when_database_is_up(pg_url):
    r = await get_health(pg_url)
    assert r.status_code == 200
    assert HealthResponse.model_validate(r.json()) == HealthResponse(
        status="ok", server_version=__version__, protocol_version=PROTOCOL_VERSION, database="ok")

async def test_health_503_when_database_is_down():
    r = await get_health("postgresql+asyncpg://u:p@127.0.0.1:1/none")
    assert r.status_code == 503
    body = HealthResponse.model_validate(r.json())
    assert (body.status, body.database) == ("degraded", "unavailable")
```

- [ ] **Step 2: Run the tests and check that they fail**

Run: `uv run pytest packages/protocol/tests/test_health.py packages/server/tests/test_health.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement `HealthResponse`, `create_app`, the health router and `serve.main`**

The router reads the engine from `request.app.state`. Re-export `HealthResponse` from
`taleweaver_protocol/__init__.py`.

- [ ] **Step 4: Run the tests and check that they pass**

Run: `uv run pytest packages -q`
Expected: PASS

- [ ] **Step 5: Add the server image and the compose `api` service**

`deploy/server.Dockerfile`:
- Base it on `python:3.12-slim` and copy the `uv` binary in from the
  `ghcr.io/astral-sh/uv` image (pin a tag, for example `0.9.0`).
- Run `uv sync --frozen --no-dev --package taleweaver-server`.
- Run as a non-root user, with `CMD ["taleweaver-server"]` and `EXPOSE 8000`.

The `api` service:
- builds from the repo root with that Dockerfile
- uses `env_file: ../.env`, with `TALEWEAVER_DATABASE_URL` pointing at host `db`
- `depends_on` the healthy `db` service
- binds the port to `127.0.0.1:8000`

Caddy and the worker come in later plans.

- [ ] **Step 6: Check the stack by hand**

Run:
```bash
cp -n .env.example .env
docker compose -f deploy/compose.yml up -d --build
curl -s localhost:8000/api/v1/health
```
Expected: `{"status":"ok","server_version":"0.1.0","protocol_version":"1.0","database":"ok"}`

Then run `docker compose -f deploy/compose.yml stop db` and the `curl` again. Expected:
HTTP 503 with `"database":"unavailable"`, within about 3 seconds. Finish with
`docker compose -f deploy/compose.yml down`.

- [ ] **Step 7: Commit**

```bash
git add -A && git commit -m "feat(server): FastAPI app with health check, entrypoint and compose stack"
```

---

### Task 5: Client command: version and server check

**Files:**
- Create: `packages/client/src/taleweaver_client/{server_check,cli}.py`
- Test: `packages/client/tests/{test_server_check,test_cli}.py`

**Interfaces:**
- Consumes: `PROTOCOL_VERSION`, `is_compatible` and `HealthResponse` from
  `taleweaver_protocol`.
- Produces:
  - `server_check.normalize_server_url(raw: str) -> str`: strips whitespace, adds
    `https://` when there's no scheme, and drops trailing slashes.
  - `@dataclass(frozen=True) class ServerCheck: ok: bool; message: str`
  - `server_check.check_server(url: str, *, transport: httpx.BaseTransport | None = None) -> ServerCheck`:
    a GET to `<normalized>/api/v1/health` with a 5-second timeout. It accepts both 200
    and 503 bodies. The messages are exact:
    - **OK:** `Connected to TaleWeaver {server_version} (protocol {protocol_version}, database {database}).`
    - **Incompatible** (`ok=False`): `Server speaks protocol {server}, this client speaks {client}. Run "taleweaver update".`
    - **Unreachable or not TaleWeaver** (`ok=False`): `Cannot reach a TaleWeaver server at {url}: {reason}`
  - `cli.main(argv: Sequence[str] | None = None) -> int`, using argparse. `--version`
    prints `taleweaver {__version__} (protocol {PROTOCOL_VERSION})`. `ping URL` prints
    the check's message and returns 0 when `ok`, else 1.

- [ ] **Step 1: Write the failing tests**

```python
# packages/client/tests/test_server_check.py
import httpx, pytest
from taleweaver_client.server_check import check_server, normalize_server_url

@pytest.mark.parametrize(("raw", "url"), [
    ("example.com", "https://example.com"),
    ("example.com/", "https://example.com"),
    ("  http://localhost:8000/ ", "http://localhost:8000"),
    ("https://tw.example.com/base//", "https://tw.example.com/base"),
])
def test_normalize_server_url(raw, url):
    assert normalize_server_url(raw) == url

def serving(status: int, body: dict) -> httpx.MockTransport:
    return httpx.MockTransport(lambda req: httpx.Response(status, json=body))

HEALTH = dict(status="ok", server_version="0.1.0", protocol_version="1.0", database="ok")

def test_compatible_server():
    c = check_server("tw.example", transport=serving(200, HEALTH))
    assert c.ok and c.message == "Connected to TaleWeaver 0.1.0 (protocol 1.0, database ok)."

def test_degraded_server_is_still_reported():
    body = HEALTH | {"status": "degraded", "database": "unavailable"}
    c = check_server("tw.example", transport=serving(503, body))
    assert c.ok and "database unavailable" in c.message

def test_newer_major_protocol_tells_player_to_update():
    c = check_server("tw.example", transport=serving(200, HEALTH | {"protocol_version": "2.0"}))
    assert not c.ok
    assert c.message == 'Server speaks protocol 2.0, this client speaks 1.0. Run "taleweaver update".'

def test_not_a_taleweaver_server():
    c = check_server("tw.example", transport=serving(200, {"hello": "world"}))
    assert not c.ok and c.message.startswith("Cannot reach a TaleWeaver server at https://tw.example:")

def test_connection_refused():
    def refuse(req): raise httpx.ConnectError("refused")
    c = check_server("tw.example", transport=httpx.MockTransport(refuse))
    assert not c.ok and "refused" in c.message
```

```python
# packages/client/tests/test_cli.py
from taleweaver_client.cli import main

def test_version(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == "taleweaver 0.1.0 (protocol 1.0)"

def test_ping_exit_code(monkeypatch, capsys):
    from taleweaver_client import cli, server_check
    monkeypatch.setattr(cli, "check_server", lambda url: server_check.ServerCheck(False, "nope"))
    assert main(["ping", "x"]) == 1
    assert "nope" in capsys.readouterr().out
```

Implement `--version` as a plain flag that returns 0, not with argparse's `version`
action, so `main` returns instead of exiting.

- [ ] **Step 2: Run the tests and check that they fail**

Run: `uv run pytest packages/client -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement `server_check.py` and `cli.py`**

- [ ] **Step 4: Run the tests and check that they pass**

Run: `uv run pytest packages/client -q`
Expected: PASS

- [ ] **Step 5: Check it end to end against the compose stack**

Run: `docker compose -f deploy/compose.yml up -d --build && uv run taleweaver ping http://localhost:8000`
Expected: `Connected to TaleWeaver 0.1.0 (protocol 1.0, database ok).` and exit 0. Then
run `docker compose -f deploy/compose.yml down`.

- [ ] **Step 6: Commit**

```bash
git add -A && git commit -m "feat(client): taleweaver --version and ping with protocol check"
```

---

### Task 6: CI, CLAUDE.md and README

**Files:**
- Create: `.github/workflows/ci.yml`, `CLAUDE.md`, `README.md`

**Interfaces:**
- Consumes: the test command and markers from Tasks 1–5.

- [ ] **Step 1: Write the CI workflow**

`ci.yml` runs on push and pull request, with two jobs:
- **`linux`** (`ubuntu-latest`, which has Docker): `astral-sh/setup-uv`, then
  `uv sync --locked`, then `uv run pytest -q`.
- **`windows`** (`windows-latest`): `uv sync --locked`, then
  `uv run pytest -q packages/protocol packages/engine packages/client`. This is the
  spec's Windows promise for the client.

- [ ] **Step 2: Write `CLAUDE.md`**

It covers:
- **Commands:**
  - `uv sync`
  - `uv run pytest -q`, the whole gate
  - `uv run pytest -q -m "not docker and not slow"`, the quick loop
  - `docker compose -f deploy/compose.yml up -d --build`
  - `uv run taleweaver ping http://localhost:8000`
- **Package map and dependency direction.**
- **The server layers.**
- **The confinement table** (`tests/confinement.py` `RULES`): add rows there, never
  exceptions elsewhere.
- **The composition-root rule:** collaborators go on `app.state` or in constructors, with
  no globals.
- **Secrets rules:** `.env` is never committed or read into output. Never read
  InfinityRoll's `config.yml`. Scope InfinityRoll reads to `src/`, `tests/` and
  `docs/`.
- **Pointers** to the spec and the plans folder.

`README.md` says what TaleWeaver is in two lines, then gives the quick start (copy
`.env.example`, compose up, ping) and the test command.

- [ ] **Step 3: Run the full gate**

Run: `uv lock --check && uv run pytest -q`
Expected: PASS. Every test passes, including `docker` and `slow`.

- [ ] **Step 4: Commit**

```bash
git add -A && git commit -m "ci: linux and windows workflow; CLAUDE.md and README"
```

---

## After this plan

Plan 2 (Engine) is written next, from spec Section 7 and InfinityRoll's `src/rules/` as
the reference. It covers the dice, checks, effects, budget, content and pack schema,
prices and reward tiers, progression, combat and the pack converter.
