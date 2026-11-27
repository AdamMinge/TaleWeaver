# Plan 8b: The Games Inspector and the Data Browser — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An admin can look inside any game and the database.
- **Games** (`/admin/games`): a list filtered by status, owner or title, and one page per
  game showing:
  - its state
  - its party and bag
  - its story
  - its turns, with each plan and its results
  - its memory and facts, secrets included
  - its spend

  The admin can archive or delete a game, or export it as a JSON bundle.
- **The data browser** (`/admin/data`): read-only, paginated views of the main tables,
  scoped by game. There is no SQL console.
- **8a's carry-overs:**
  - admin user changes become single-field updates
  - limits are checked against what the database can store
  - a CSRF value with non-ASCII characters is refused rather than raising

**Architecture:** This is the second of milestone 8's three plans (8a merged; 8c will
cover packs and settings).
- `application/admin_games.py` holds the use cases.
- The data browser is a new read-only port, `BrowseRepository`, over a fixed list of
  tables and columns. Columns that hold secrets (hashes, embeddings) are never in it.
  - It is implemented in `adapters.db` (SQL) and in the fakes.
  - The pages reuse 8a's shell (session, CSRF, layout, the flash cookie, the headers).

**Tech Stack:** FastAPI, Jinja2, and SQLAlchemy Core (in `adapters.db` only). There is no
migration: deleting a game cascades, and usage keeps its rows with `game_id` set to null,
since 0002.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`, §11 Admin panel:
- Games: list and filter; inspect state, party sheets, log, turns with plan and results,
  memory docs, facts including secrets, and usage; archive or delete; export as a JSON
  bundle.
- Data browser: read-only, paginated views of the main tables, scoped by game; no raw SQL
  console.

## Global Constraints

- **Admins only.** Every page and action uses 8a's `admin_session`, every POST uses
  `check_csrf`, and every change writes an audit row in the same unit of work:
  - `"archive_game"`
  - `"delete_game"`, with detail holding the title and owner
  - `"export_game"`, since an export is a read worth recording
- **Deleting is deliberate.**
  - The delete form asks for the game's title, typed exactly. A mismatch refuses with
    `"Type the game's title to delete it."`.
  - Deletion removes the game and everything it owns, through the database's cascades.
  - Usage rows stay, with `game_id` set to null, so spend history survives.
- **The export** is `application/json`, downloaded as `taleweaver-game-{id}.json`. It
  holds:
  - `format: 1`, the game, its state and its content snapshot
  - the party, the bag and the entities
  - facts and memory docs, without embeddings
  - turns, the story, notes and usage
  - an `exported_at` time

  It never holds password hashes, tokens or embeddings.
- **The data browser** shows only the tables and columns on its allow-list:
  - `users`: never `password_hash`
  - `invites`: never `code_hash`
  - `auth_tokens`: never shown
  - `memory_docs`: never `embedding`

  Other rules:
  - JSON and long text are cut to 300 characters, with a "…" mark.
  - There are 50 rows per page.
  - Tables with a `game_id` take `?game=<uuid>`. A malformed uuid is ignored.
  - An unknown table name is a 404 page.
- **Inspector pages page their long lists:** the story (100 blocks per page) and turns
  (20 per page).
- **8a's carry-overs:**
  - `UserRepository.save` is replaced by `set_disabled(id, disabled)`,
    `set_password_hash(id, hash)` and `set_limits(id, daily, monthly)`, so concurrent
    admin actions can't overwrite each other.
  - A limit must be at least 0 and below 10^8, with at most two decimal places:
    `"A limit can have at most two decimals."` and `"A limit must be below 100,000,000."`.
  - `check_csrf` compares bytes.
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Secrets in the inspector, the export and the browser.**
   - No page or export contains a password hash, a token hash, an invite code hash, or an
     embedding vector.
   - Secret facts and entities are shown to the admin, marked `[secret]`. This is by
     design, per the spec.
2. **Delete safety.**
   - The title confirmation is exact, case included.
   - A game with a pending fight, an open connection, or a job queued can still be
     deleted. The connection gets `not_found` on its next message, and queued jobs for
     the game are removed with it (cascade).
   - Usage survives with no game.
3. **Escaping everywhere.** Titles, story text, entity names, plans and turn input are
   player- or model-written. All are rendered escaped, including inside JSON shown on
   pages.
4. **The browser's inputs.** Unknown tables, uuid-looking garbage in `?game=`, huge or
   negative page numbers, and tables without a `game_id` given `?game=` all behave sanely,
   never as a 500.
5. **Concurrent admin changes.** A reset and a disable of the same user at the same time
   both stick (single-field updates), and a disabled user stays disabled.

---

### Task 1: 8a's carry-overs — single-field user updates, limit checks, CSRF bytes

**Files:**
- Modify: `domain/ports.py`, `adapters/db/repositories.py`, `tests/fakes.py`,
  `application/admin.py`, `entrypoints/admin/routes.py` (`_amount`) and
  `entrypoints/admin/session.py`
- Test: `test_repository_contract.py`, `test_admin.py`, `test_admin_web.py`

- [ ] **Step 1: Write the failing tests:**
  - `test_single_field_updates_keep_the_rest` (contract):
    - `set_disabled` leaves the hash and the limits alone.
    - `set_password_hash` leaves `disabled` alone.
    - `set_limits` leaves both alone.
  - `test_a_stale_reset_cannot_re_enable` (`test_admin.py`): a reset whose user row was
    read before a committed disable leaves the user disabled.
  - `test_limits_check_scale_and_range` (web):
    - `0.005` is refused with the decimals sentence.
    - `1e9` is refused with the range sentence.
    - `99999999.99` is accepted.
  - `test_non_ascii_csrf_is_refused_not_a_500`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Remove `UserRepository.save`; its callers switch to the
  single-field updates.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "fix(admin): single-field user updates, limit checks, CSRF as bytes"`

---

### Task 2: The games inspector

**Files:**
- Modify: `domain/ports.py`, `adapters/db/repositories.py` and `tests/fakes.py`:
  - `GameRepository.search(status, owner_id, text, limit, offset) -> list[Game]`: most
    recently played first. `text` matches the title, case-insensitively.
  - `GameRepository.delete(id)`
  - `TurnRepository.page(game_id, limit, offset)`: newest first
  - `StoryRepository.page(game_id, limit, offset)`: newest first
  - `MemoryRepository.all_docs(game_id) -> list[MemoryDoc]`
  - `NoteRepository.list` exists
  - `UsageRepository.records` exists
- Create: `application/admin_games.py`:
  - `SearchGames(...).execute(admin, status, owner, text, page)`: `owner` is a username,
    and an unknown one gives an empty list
  - `InspectGame(...).execute(admin, game_id, story_page, turn_page) -> GameInspection`:
    - the game and its owner
    - the state
    - the party sheets, as `sheet_panel` rows
    - the bag
    - entities, secrets included and marked
    - facts, secrets included
    - memory docs
    - the turns page and the story page
    - usage total and the last 50 usage records
  - `ArchiveGameAsAdmin`
  - `DeleteGame(...).execute(admin, game_id, typed_title)`
  - `ExportGame(...).execute(admin, game_id) -> dict`: the bundle, audited
- Create: templates `games.html` (filters and table), `game.html` (sections; plan and
  results JSON pretty-printed inside `<pre>`, escaped) and `delete_game.html` (the
  confirm form)
- Modify: `entrypoints/admin/routes.py`:
  - `GET /admin/games`
  - `GET /admin/games/{id}`
  - `POST /admin/games/{id}/archive`
  - `GET` and `POST /admin/games/{id}/delete`
  - `GET /admin/games/{id}/export`, with `Content-Disposition: attachment`
  - `base.html` gains a "Games" link
- Test: `test_repository_contract.py`, `packages/server/tests/test_admin_games.py` (new),
  `test_admin_web.py`

- [ ] **Step 1: Write the failing tests:**
  - **Contract:**
    - `test_games_search_filters_by_status_owner_and_title`
    - `test_delete_game_cascades_and_keeps_usage`
    - `test_turns_and_story_pages_newest_first`
    - `test_all_docs`
  - **`test_admin_games.py`**, with a game played through a scripted GM turn and a secret
    entity:
    - `test_inspection_has_everything_secrets_marked`
    - `test_delete_needs_the_exact_title_and_is_audited`
    - `test_export_bundle_round_trips_and_has_no_secrets`: the JSON parses, it has every
      section, and it contains no `password_hash`, `token_hash` or `embedding` key.
    - `test_archive_is_audited`
  - **`test_admin_web.py`:**
    - `test_games_page_filters`
    - `test_game_page_escapes_story_plans_and_titles`
    - `test_export_downloads_as_an_attachment`
    - `test_delete_flow_with_a_wrong_then_right_title`
    - `test_an_open_connection_to_a_deleted_game_gets_not_found`, which uses the play
      WebSocket and `NotFoundError`
    - `test_bad_game_ids_are_404_pages`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** If the play WebSocket doesn't already refuse a message for a
  game that no longer exists, make it do so in `_still_signed_in`'s neighbour: the
  per-message check reloads `owned_game`.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): the games inspector — inspect, archive, delete, export"`

---

### Task 3: The data browser

**Files:**
- Modify: `domain/ports.py`, which gains:
  - `BrowseRepository`: `tables() -> list[BrowseTable]` and
    `rows(table, game_id, limit, offset) -> BrowsePage`
  - `BrowseTable(name, columns, scoped)`
  - `BrowsePage(columns, rows: list[list[str]], more: bool)`
  - `UnitOfWork.browse`
- Modify: `adapters/db/repositories.py` (`SqlBrowse`, built from an allow-list mapping
  each table to its `Table` and its shown columns) and `tests/fakes.py` (`MemoryBrowse`,
  built from the same allow-list over the in-memory models)
- Create: `application/admin_data.py` (`BrowseData(...).execute(admin, table, game,
  page)`), templates `data.html` (the table list) and `data_table.html`
- Modify: `entrypoints/admin/routes.py` (`GET /admin/data` and
  `GET /admin/data/{table}`; `base.html` gains a "Data" link)
- Test: `test_repository_contract.py`, `test_admin_web.py`

**Interfaces:** the allow-list, in this order:
- `users` (id, username, role, disabled, created_at, limits)
- `games`
- `game_state`
- `party_members`
- `inventory`
- `entities`
- `facts`
- `memory_docs` (no embedding)
- `turns`
- `story_blocks`
- `notes`
- `usage`
- `jobs`
- `invites` (id, role, created_by, created_at, expires_at, used_by, used_at)
- `audit_log`

Cells are strings: JSON is dumped compactly, cut to 300 characters with "…", and `None`
shows as `""`.

- [ ] **Step 1: Write the failing tests:**
  - **Contract:**
    - `test_browse_lists_the_allow_list`
    - `test_browse_rows_page_and_scope_by_game`
    - `test_browse_never_shows_secret_columns`: in the users rows, no cell starts with
      the test hasher's `plain:`.
  - **Web:**
    - `test_data_index_and_a_table_page`
    - `test_data_unknown_table_is_404`
    - `test_data_bad_game_and_page_values_are_ignored`
    - `test_data_cells_are_escaped_and_cut`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): the read-only data browser"`

---

## Settled here

- **The data browser is our own, not starlette-admin.** Its 1.0.4 release would work over
  a custom data layer, but:
  - its pages use inline scripts and styles, which 8a's `Content-Security-Policy:
    default-src 'self'` blocks
  - it loads a font from an outside site
  - it brings its own session, signed cookies and flash messages next to ours

  A fixed allow-list rendered through our one table template costs less than loosening
  the admin's security headers.
- **Secrets are visible to admins.** The spec's inspector includes "facts including
  secrets": the admin is the GM's operator. Secret items are marked, not hidden.
- **Exports include the player's notes.** An export is the game's backup, and a backup
  without notes would lose the player's own writing. The inspector doesn't show notes;
  the data browser does, read-only, as the spec's "main tables".
