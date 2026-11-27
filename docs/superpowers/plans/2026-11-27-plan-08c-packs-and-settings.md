# Plan 8c: Packs and Settings in the Admin Panel — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The last part of the admin panel.
- **Packs** (`/admin/packs`):
  - Upload a pack as a zip. It is validated and shown with its report (every problem, or
    the entry counts per kind) as an unpublished draft.
  - Publish the draft, or discard it.
  - Export any version as a zip.
  - Browse a version's resolved entries.
  - Choose the default pack, which the client's new-game wizard puts first.
- **Settings** (`/admin/settings`), all editable without a restart:
  - the main and cheap models
  - the price table
  - the default spending limits
  - the memory cadence (turns per memory pass, and idle minutes before a recap)

  The provider and the API keys are shown read-only: the keys only as "set" or "not set".

**Architecture:** This is the last of milestone 8's three plans.
- **Packs reuse what exists.** `pack_versions.published` already separates drafts from
  live versions, and `PublishPackVersion` already validates against published ancestors.
  - An upload becomes `UploadPack`, which stores an unpublished version when it is valid.
  - `PublishDraft` re-validates and flips `published`.
  - Entries are browsed by resolving a version on demand (`load_pack`). No `pack_entries`
    table is needed.
- **Settings** live in a new `server_settings` table (key → JSONB, migration 0011).
  - **`LiveSettings`** (application) is the one place every consumer reads them from:
    metering's prices, `CheckSpend`/`CostReport` limits, the GM's models, and the memory
    cadence.
  - It holds an immutable snapshot of the code and environment defaults merged with the
    stored overrides.
  - It refreshes when the admin saves (in that process), and every 30 seconds in the API
    and the worker.
- **Pages** reuse 8a's shell: the session, CSRF, the flash cookie and the headers.

**Tech Stack:** `zipfile` (stdlib), `taleweaver_engine.packs` (`PackFiles`, `load_pack`,
`parse_manifest`, `pack_fingerprint`, `PackError`), FastAPI forms with `UploadFile`
(python-multipart), and SQLAlchemy Core and Alembic (migration 0011).

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §11 Admin panel: Packs (upload a zip, see the validation report and publish it as a new
  version; export any version as a zip; browse entries; set the default pack) and Settings
  (provider and models, the price table, default limits, memory cadence; API keys shown as
  "set" or "not set").
- §10 `server_settings`
- §8.4: models editable in the admin panel, and the price table set in the admin panel

## Global Constraints

- **Admins only**, with CSRF on every POST and an audit row for every change:
  - `"upload_pack"`, `"publish_pack"` and `"discard_pack"`, each with the pack id and
    revision
  - `"set_default_pack"`
  - `"set_models"`, `"set_prices"`, `"set_limits_default"` and `"set_memory"`, each with
    the new values. Never a key.
- **Zip uploads are untrusted:**
  - at most 5 MB uploaded, 20 MB uncompressed, and 400 files
  - names only from `pack.yml`, `setting.md` and `*.yaml`/`*.yml`, at the root or inside
    exactly one top folder
  - never extracted to disk: read in memory
  - names with `..`, absolute paths or backslashes refused
  - text decoded as UTF-8, with a refusal naming the file

  A breach refuses with one sentence (`"The zip is too large (more than 5 MB)."`, and so
  on).
- **The validation report is the engine's.**
  - `PackError.errors`, one line each, shown as a list. Nothing is stored for an invalid
    upload.
  - A valid upload shows the entry counts by kind, the ancestors it extends, and its
    checksum.
  - The same files as the latest published version refuse with
    `"These files are already the latest published version."`.
- **Publishing:**
  - It re-validates against the ancestors published now, since they may have changed
    since the upload.
  - Only drafts can be published or discarded. A published version is never changed or
    deleted.
- **The default pack** must have a published version. `ListPacks` marks it
  (`PackInfo.default: bool = False`, an additive field in the protocol package's REST
  models). The client's wizard lists it first.
- **Settings:**
  - Models are validated with the existing `check_models` for the configured provider.
  - Prices are dollars per million tokens: four non-negative decimals per model with at
    most four decimal places. A model may be added or removed from the overrides; the
    code's table stays the fallback.
  - Default limits follow 8b's `check_limit`.
  - Memory cadence: the window is 2–50 turns, and idle is 5–1440 minutes.
  - API keys appear only as "set" or "not set", from `SecretStr` presence. The provider is
    read-only, since it needs a restart and a key.
- **One source of truth:** no consumer reads `PRICES`, `MEMORY_WINDOW`, `IDLE_MINUTES` or
  the configured models and limits directly any more; they all read `LiveSettings`. Tests
  build `LiveSettings` from defaults, so existing behaviour holds.
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Zip bombs and odd archives.** A zip with a huge uncompressed size, thousands of
   entries, nested folders, `../` names, a symlink entry, invalid UTF-8, or no `pack.yml`
   is refused with a sentence. It is never a 500, and nothing is written.
2. **Drafts never reach players.**
   - `latest_published` and the game creation catalog ignore drafts.
   - A game created mid-review uses the live version.
   - A draft whose ancestors changed fails to publish with the new report.
3. **Settings reach every process.**
   - A price change made in the API changes what the worker's memory pass charges within
     30 seconds.
   - A models change applies to the next turn.
   - A failing refresh keeps the last good snapshot and logs it. It never crashes the
     loop.
4. **Settings can't break the server.**
   - A model id from the other provider, a negative price, a window of 0, or an empty
     model is refused with a sentence.
   - Clearing an override falls back to the default.
5. **Secrets on the settings page.** Neither the page nor any audit row ever shows a key's
   value, and the page shows "set" or "not set" only.

---

### Task 1: Pack uploads, drafts, publishing and export

**Files:**
- Modify: `domain/ports.py`, `adapters/db/repositories.py` and `tests/fakes.py`:
  - `PackRepository.versions(pack_id) -> list[PackVersion]`: newest first, drafts included
  - `PackRepository.set_published(id)`
  - `PackRepository.delete_draft(id) -> bool`: unpublished versions only
- Create: `application/pack_admin.py`:
  - `read_zip(data: bytes) -> PackFiles`: the limits above. It raises `PackUploadError`
    (a `DomainError`).
  - `UploadPack(...).execute(admin, data) -> UploadReport`. `UploadReport` holds `ok`,
    `errors: list[str]`, `version: PackVersion | None` (the draft), `counts: dict[str,
    int]`, `extends: list[str]` and `checksum`.
  - `PublishDraft(...).execute(admin, version_id) -> UploadReport`: re-validated
  - `DiscardDraft(...).execute(admin, version_id)`
  - `ExportVersion(...).execute(admin, version_id) -> tuple[str, bytes]`: the file name
    (`{pack}-r{revision}.zip`) and the zip bytes, with `pack.yml`, the entry files and
    `setting.md`
  - `ListPackVersions(...).execute(admin) -> list[PackRow]`: every pack with its
    versions and their state
- Create: templates `packs.html` (packs, versions, upload form with
  `enctype="multipart/form-data"`), `pack_report.html` and `pack.html` (one pack's
  versions)
- Modify: `entrypoints/admin/routes.py`:
  - `GET /admin/packs`
  - `POST /admin/packs/upload` (`UploadFile`, read with a 5 MB cap)
  - `POST /admin/packs/versions/{id}/publish` and `/discard`
  - `GET /admin/packs/versions/{id}/export`
  - `GET /admin/packs/{pack_id}`
- Test: `test_repository_contract.py`, `packages/server/tests/test_pack_admin.py` (new),
  `test_admin_web.py`

- [ ] **Step 1: Write the failing tests:**
  - **Contract:**
    - `test_versions_list_drafts_and_published`
    - `test_set_published_and_delete_draft_only`
    - `test_latest_published_ignores_drafts`
  - **`test_pack_admin.py`:**
    - `test_read_zip_accepts_root_and_one_folder`
    - `test_read_zip_refusals`: too big, too many files, nested folders, `..`, an
      absolute name, a backslash, a symlink entry (external attribute bits), invalid
      UTF-8, no `pack.yml`, and an extra non-pack file.
    - `test_an_invalid_upload_reports_every_problem_and_stores_nothing`
    - `test_a_valid_upload_is_a_draft_until_published`: the catalog still shows the old
      revision, and after publishing the new one.
    - `test_the_same_files_as_the_latest_are_refused`
    - `test_publish_re_validates_against_todays_ancestors`: a child pack's draft fails
      once its parent's newer published version drops an entry it uses.
    - `test_discard_only_drafts`
    - `test_export_round_trips_through_read_zip`
    - `test_every_change_is_audited`
  - **`test_admin_web.py`:**
    - `test_packs_page_upload_report_publish_flow`, uploading through the multipart form
    - `test_upload_refusal_shows_the_sentence`
    - `test_export_downloads_a_zip`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): pack uploads as drafts, the validation report, publish and export"`

---

### Task 2: Server settings, LiveSettings, browsing entries and the default pack

**Files:**
- Create: `adapters/db/migrations/versions/0011_server_settings.py`, adding
  `server_settings(key text pk, value jsonb not null, updated_at timestamptz,
  updated_by uuid fk users null)`. Its downgrade refuses while rows exist.
- Modify: `domain/ports.py` (`SettingsRepository`: `all() -> dict[str, Any]`, `put(key,
  value, at, by)`, `delete(key)`; `UnitOfWork.settings`), `adapters/db`, and the fakes
- Create: `application/settings.py`:
  - `Settings` defaults: `Defaults(models, prices, daily_limit, monthly_limit,
    memory_window, idle_minutes)`, built in `wiring` from config and `PRICES`
  - `Snapshot` (frozen): `models`, `prices: Mapping[str, Price]`, `daily_limit`,
    `monthly_limit`, `memory_window`, `idle_minutes`, and `default_pack: str` (`""` for
    none)
  - `LiveSettings(uow_factory, defaults, clock)`:
    - `.snapshot` (sync)
    - `async refresh()`, which keeps the last good snapshot on failure and logs it
    - `async run(every=30)`, the loop for the lifespan and the worker
- Modify:
  - `application/catalog.py`: `ListPacks` marks the default
  - `packages/protocol/src/taleweaver_protocol/catalog.py`: `PackInfo.default: bool =
    False`
  - `application/pack_admin.py`:
    - `BrowseEntries(...).execute(admin, version_id, kind) -> EntriesPage`: kinds with
      counts, and the entries of one kind with id, name and a JSON dump cut at 2 000
      characters
    - `SetDefaultPack(...).execute(admin, pack_id)`
  - the pack pages, which gain "browse" and "make default"
  - `entrypoints/api/app.py` (the lifespan starts `live.run`)
  - `entrypoints/worker.py` (the worker runs it too)
  - `entrypoints/wiring.py` (`Services.live`)
- Modify the client: `ui/new_game.py` lists the default pack first and highlights it
- Test: `test_repository_contract.py`, `packages/server/tests/test_settings.py` (new),
  `test_pack_admin.py`, `test_admin_web.py`, `packages/client/tests/test_ui_flow.py`

- [ ] **Step 1: Write the failing tests:**
  - **Contract:** `test_settings_put_all_delete`
  - **`test_settings.py`:**
    - `test_snapshot_is_the_defaults_until_overridden`
    - `test_refresh_merges_overrides_and_keeps_the_last_good_on_failure`, with a factory
      that raises
    - `test_run_refreshes_on_its_period` (a fake sleep)
  - **`test_pack_admin.py`:**
    - `test_browse_entries_by_kind`
    - `test_default_pack_must_be_published_and_is_marked_in_the_catalog`
  - **Client:** `test_wizard_lists_the_default_pack_first`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): server settings with a live snapshot, entry browsing and the default pack"`

---

### Task 3: The settings page, and every consumer reads LiveSettings

**Files:**
- Modify:
  - `application/metering.py`: `cost_of(usage, model, prices)`. `MeteredLLM` takes
    `live` and charges by `live.snapshot.prices`, falling back to the dearest known price
    for an unknown model, as today. `CheckSpend` and `CostReport` take their limits from
    `live`.
  - `application/admin.py`: `ListUsers`, `UserDetail` and `SetLimits` take their defaults
    from `live`.
  - `application/brain/game_master.py`, `memory.py` and `recap.py`: models,
    `MEMORY_WINDOW` and `IDLE_MINUTES` from `live`.
  - `entrypoints/wiring.py` and `entrypoints/worker.py`
- Create: `application/settings_admin.py`:
  - `SettingsView(...).execute(admin) -> SettingsPage`: the provider, keys set or not
    set, models, prices (defaults, with overrides marked), limits and cadence
  - `SaveModels`, `SavePrices` (one model's row: set or remove), `SaveDefaultLimits` and
    `SaveMemory`. Each validates, stores, audits and calls `live.refresh()`.
- Create: template `settings.html`
- Modify: routes (`GET /admin/settings`, `POST /admin/settings/models`, `/prices`,
  `/limits` and `/memory`; `base.html` gains "Packs" and "Settings")
- Test: `packages/server/tests/test_settings.py`, `test_metering.py`,
  `test_game_master.py`, `test_admin_web.py`

- [ ] **Step 1: Write the failing tests:**
  - **`test_settings.py`:**
    - `test_save_models_validates_against_the_provider`
    - `test_save_prices_adds_overrides_and_removes`
    - `test_save_limits_and_memory_ranges`
    - `test_every_save_is_audited_without_keys`
  - **`test_metering.py`:** `test_metered_calls_charge_the_live_price_table`, where an
    override changes the cost of the next call.
  - **`test_game_master.py`:**
    - `test_the_next_turn_uses_the_live_models`
    - `test_the_memory_window_comes_from_live_settings`, where a window of 2 enqueues
      the pass after 2 turns.
  - **`test_admin_web.py`:**
    - `test_settings_page_shows_keys_only_as_set_or_not_set`, run with a test key value
      set: the value is not in the HTML.
    - `test_settings_forms_save_and_refuse_with_sentences`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Remove the module constants' direct uses. `PRICES` stays as
  the default table in `metering.py`, and `MEMORY_WINDOW`/`IDLE_MINUTES` stay as
  defaults in `brain/memory.py`. Only `wiring` builds `Defaults` from them.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(admin): the settings page, and the server reads live settings"`

---

## Settled here

- **An upload is a draft.** The existing `published` flag keeps it from players until an
  admin has read the report and pressed Publish, and publishing re-validates, so nothing
  stale goes live.
- **No `pack_entries` table.** A version's entries are resolved on demand from its stored
  files with the same `load_pack` the game uses, so the browser shows exactly what a new
  game would get.
- **The provider is read-only.** Switching between Anthropic and OpenAI needs that
  provider's key in the environment and a restart, so the page shows it rather than
  pretending it can change it.
- **Settings refresh every 30 seconds, plus at once on save in the admin's process.** That
  is simple, works across the API and the worker, and puts no read on every turn.
