# Milestone 9a: release — the client served by the server, update, limits, production deploy

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a friend installs the client from the server with one command and updates it
with `taleweaver update`; the server refuses oversized requests before reading them; the
operator deploys with one production Compose file behind HTTPS and has backups.

**Architecture:** the server image builds the client and protocol wheels at image build
time and serves them as a PEP 503 "simple" index under `/client/simple/`, with a
`/client` page of install instructions. The client's `update` reinstalls itself with uv
from the saved server's index. A pure-ASGI middleware caps request bodies. Production is
`deploy/compose.prod.yml`: Caddy (automatic HTTPS) in front of the api and worker, with
Postgres private; backups are a `pg_dump` script plus documented cron and restore.

**Tech Stack:** FastAPI/Starlette, uv (`uv build`, `uv tool install`), Docker Compose,
Caddy 2, Postgres 17 + pgvector.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md` Sections 12
(distribution), 15 (deployment), 16 item 9; the inline client design for the client.

## Global Constraints

- **The install line** (spec §12):
  `uv tool install taleweaver --index <server>/client/simple/`; other dependencies come
  from PyPI. uv's default first-index strategy means `taleweaver` and
  `taleweaver-protocol` only ever come from the server's index (no dependency confusion).
- **The index** follows PEP 503: `/client/simple/` lists the two projects;
  `/client/simple/<project>/` links each wheel as `../../files/<wheel>#sha256=<hex>`;
  `/client/files/<wheel>` serves it. Project names are normalized (PEP 503). Unknown
  projects or files are 404. Nothing outside the wheels directory is ever served
  (no path traversal: names are matched against the directory listing, never joined).
- **The wheels directory** is `TALEWEAVER_CLIENT_WHEELS_DIR` (default `""`: no index; the
  pages say the client isn't published on this server). The image sets it.
- **`taleweaver update`**: runs `uv tool install --reinstall taleweaver --index
  <saved server>/client/simple/`; without a saved server it says to log in first; without
  `uv` on PATH it prints the command to run. It never prints the token.
- **`taleweaver ping`** follows redirects (an `http://` URL served over HTTPS works).
- **Body limits:** 6 MB for `POST /admin/packs/upload` (the 5 MB zip plus the form),
  64 KB for every other request; a larger declared `Content-Length` is refused with 413
  before the app runs, and a chunked body is cut off with 413 once it passes the limit.
  The 413 body is JSON for `/api/…` and plain text elsewhere: `Request too large.`
- **Production Compose** (`deploy/compose.prod.yml`): only Caddy publishes ports (80,
  443); `TALEWEAVER_ENVIRONMENT=prod` for api and worker; `restart: unless-stopped` for
  every service; Postgres with a named volume and no published port; Caddy's data and
  config in named volumes; the domain from `TALEWEAVER_DOMAIN`.
- **Never** run `docker compose config` (it prints `.env`); tests read the YAML files.
- Finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Path traversal and odd names** on `/client/files/…` and `/client/simple/<project>/`
   (`..`, encoded slashes, a wheel name for the wrong project, case variants).
2. **The index works with real uv.** A test runs `uv pip install --dry-run` (or
   `uv tool install` into a temp dir) against the served index, offline for our two
   packages.
3. **Chunked uploads** without `Content-Length` are still capped; the admin upload's
   own 5 MB check still gives its sentence for 5–6 MB zips.
4. **Prod secrets:** the prod Compose never puts a secret in the file itself; Caddy
   gets no secret; the dev Compose is unchanged.
5. **`taleweaver update` on Windows:** the command is built as an argument list (no
   shell), and the URL is the saved server's, normalized.

---

### Task 1: The client index, served by the server

**Files:**
- Create: `packages/server/src/taleweaver_server/entrypoints/api/client_index.py` (a
  router: `GET /client`, `/client/simple/`, `/client/simple/{project}/`,
  `/client/files/{name}`)
- Modify: `config.py` (`client_wheels_dir: str = ""`), `entrypoints/api/app.py` (mount the
  router; the wheels dir on `app.state`), `deploy/server.Dockerfile` (a build stage runs
  `uv build --wheel --package taleweaver-protocol --package taleweaver --out-dir
  /client-wheels`; the final image copies `/client-wheels` and sets
  `TALEWEAVER_CLIENT_WHEELS_DIR=/client-wheels`)
- Test: `packages/server/tests/test_client_index.py`, a workspace test
  `tests/test_client_index_with_uv.py`

- [ ] **Step 1: failing tests:**
  - `test_the_simple_index_lists_both_projects`
  - `test_a_project_page_links_each_wheel_with_its_hash` (sha256 matches the bytes)
  - `test_wheels_download_and_unknown_names_are_404` (`../x`, `%2e%2e/x`, a protocol
    wheel asked for under `taleweaver/`, a missing file)
  - `test_names_are_normalized` (`Taleweaver_Protocol` → the protocol page)
  - `test_the_client_page_shows_the_install_line` (with the request's base URL)
  - `test_no_wheels_dir_says_so` (404 index, the `/client` page explains)
  - workspace: `test_uv_installs_the_client_from_the_index` (build the two wheels with
    `uv build` into a temp dir, serve the app on a free port, run `uv pip install
    --dry-run --index <url>/client/simple/ taleweaver` with `--offline`-safe settings, and
    check it resolves `taleweaver` and `taleweaver-protocol` from our index)
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(server): the client's install index at /client/simple/`

### Task 2: `taleweaver update`, and ping follows redirects

**Files:** `packages/client/src/taleweaver_client/cli.py`, `update.py` (new),
`server_check.py`; tests `test_cli.py`, `test_update.py`, `test_server_check.py`

- [ ] **Step 1: failing tests:** `test_update_runs_uv_with_the_saved_servers_index`
  (the argument list, no shell), `test_update_without_a_server_says_log_in_first`,
  `test_update_without_uv_prints_the_command`, `test_update_reports_uvs_failure`,
  `test_ping_follows_a_redirect_to_https` (httpx MockTransport: 308 → 200).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): taleweaver update; ping follows redirects`

### Task 3: Request body limits

**Files:** `packages/server/src/taleweaver_server/entrypoints/api/limits.py` (new, a
pure ASGI middleware), `app.py`; test `packages/server/tests/test_body_limits.py`

- [ ] **Step 1: failing tests:** `test_a_declared_oversize_body_is_413_before_the_app`
  (the route never runs), `test_a_chunked_body_is_cut_off_at_the_limit`,
  `test_the_pack_upload_takes_up_to_6_mb` (a 5.5 MB upload reaches the use case and gets
  "The zip is too large (more than 5 MB)."), `test_api_413_is_json`,
  `test_websockets_are_untouched`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(server): request body limits before the app reads them`

### Task 4: Production Compose with HTTPS, backups and deploy notes

**Files:** `deploy/compose.prod.yml`, `deploy/Caddyfile`, `deploy/backup.sh`,
`deploy/restore.sh`, `docs/deploy.md` (the default public-domain setup, plus the
Cloudflare Tunnel and Tailscale alternatives, the backup cron line and the restore
steps), `.env.example` (prod keys documented: `TALEWEAVER_DOMAIN`, `POSTGRES_*`),
`README.md` (install, update, deploy links); test `tests/test_deploy.py`

- [ ] **Step 1: failing tests** (reading the files, never running Compose):
  `test_only_caddy_publishes_ports`, `test_prod_services_run_in_prod_and_restart`,
  `test_postgres_is_private_with_a_volume`, `test_caddy_proxies_to_the_api_with_the_domain`,
  `test_no_secret_values_in_the_prod_file` (only `env_file` and `${VAR}` references),
  `test_backup_scripts_are_valid_bash` (`bash -n`), `test_env_example_lists_every_prod_key`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(deploy): production Compose with HTTPS, backups and deploy notes`

## Settled here

- **Wheels are built into the image**, so the client a server offers is always the one
  released with it (spec: released together).
- **The 64 KB default** covers every JSON request the API takes (the largest is an
  action, 2 000 characters); only the pack upload needs more.
- **Hosting stays undecided** (spec §18): the default is Caddy on a public domain; the
  alternatives are documented, not built.
