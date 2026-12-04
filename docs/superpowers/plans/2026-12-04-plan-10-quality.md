# Milestone 10: quality — less repetition, smaller modules, the review backlog

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the same behaviour from cleaner code: one shared object for model access in the
GM, one lookup-tool runner for both providers, no module over 650 lines, CSRF enforced by
the admin router instead of by habit, and the deferred review findings that still apply
fixed.

**Architecture:** tasks 1–5 restructure without changing behaviour; the existing gate
(1166 tests, ruff, mypy strict, import-linter, confinement) proves that, and each task
adds a test that keeps the new shape from eroding. Tasks 6–8 fix real defects found in
earlier reviews, each test-first.

**Tech Stack:** the workspace as is.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md` (Sections 3–5:
architecture rules); the review findings recorded in
`.superpowers/sdd/2026-12-04-plan-09b-proof/progress.md` and earlier ledgers.

## Global Constraints

- **No behaviour change in tasks 1–5:** no URL, wire message, stored format or player-
  or admin-visible text changes. Existing tests change only where a constructor or
  signature they call changes.
- **The layer rules stand:** `domain ← application ← adapters ← entrypoints`;
  confinement rows are added in `tests/confinement.py`, never exceptions elsewhere.
- **Module size:** no module under `packages/*/src` (migrations excepted) exceeds 650
  lines once Task 4 lands.
- **Secrets:** unchanged rules — never read `.env`, never run `docker compose config`,
  never run the paid live tests.
- Finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Per-game models after the refactor:** every role still uses the game's models
   (the plan 9b tests stay green unchanged in their assertions).
2. **CSRF as a dependency:** every admin POST except `/admin/login` refuses a missing or
   wrong token with 403 before any work; the 6 MB pack upload still works (the form is
   parsed once).
3. **The route table is unchanged** by the split: the same methods and paths.
4. **Shutdown:** stopping the api or worker never leaves a refresh running against a
   disposed engine, and never hangs.
5. **The refresh lock** never deadlocks a settings save (a save refreshes after it
   commits).

---

### Task 1: One object for model access in the GM

**Files:**
- Create: `packages/server/src/taleweaver_server/application/brain/access.py`
- Modify: `brain/game_master.py`, `brain/fight_story.py`, `brain/memory.py`,
  `brain/recap.py`, `application/fight.py`, `entrypoints/wiring.py`, `tools/bench.py`
- Test: `packages/server/tests/test_model_access.py`; constructor calls in
  `test_game_master.py`, `test_fight.py`, `test_memory_pass.py`, `test_recap.py`

**Interfaces:**
- Produces:
  ```python
  LLMFor = Callable[[UUID, UUID], LLMClient]  # (user, game) -> a metered client; defined once, here

  @dataclass(frozen=True)
  class ModelAccess:
      llm_for: LLMFor
      check_spend: CheckSpend
      live: LiveSettings
      def llm(self, owner_id: UUID, game_id: UUID) -> LLMClient: ...
      async def check(self, owner_id: UUID) -> None: ...      # the spend limit
      def models(self, game: Game) -> tuple[str, str]: ...    # live.models_for(game)
  ```
- New constructors (other parameters unchanged, keyword where they were optional):
  `GameMaster(uow_factory, access, clock, builder=None, embedder=None, fights=None)`,
  `FightStory(uow_factory, access, clock, builder=None)`,
  `MemoryPass(uow_factory, access, clock)`, `PrepareRecap(uow_factory, access, clock)`.
- `FightStory.tactician(owner_id: UUID, game: Game) -> Tactician`; `make_tactician(llm,
  models: tuple[str, str], check)` takes the pair again (no per-move lookup).
  `FightService`'s `tactician_for: Callable[[UUID, Game], Tactician] | None`; `_play_on`
  reads the game once (it already reads it when the fight ends: reuse that read).

- [ ] **Step 1: failing tests** in `test_model_access.py`:
  - `test_access_hands_out_the_metered_client_the_check_and_the_games_models`: `llm(u, g)`
    returns what `llm_for(u, g)` returns; `check` raises `SpendLimitError` over the limit;
    `models(game_with(GameOptions(main_model="claude-sonnet-5-5", cheap_model="claude-opus-5")))`
    is that pair, and the server's pair for default options.
  - `test_the_tactician_needs_no_lookup`: `FightStory(...).tactician(owner, game)` for a
    game that is **not stored**, asked to pick, calls the LLM with the game's main model
    (`game_with` from `test_game_models_helpers.py`).
- [ ] **Step 2: run** → FAIL (no module `access`).
- [ ] **Step 3: implement**; delete every `_models` property and the second `LLMFor`;
  the four services keep `self._access` instead of the three separate attributes.
- [ ] **Step 4: gate** → PASS; `grep -rn "_models\b" packages/server/src` finds nothing.
- [ ] **Step 5: commit** `refactor(brain): one ModelAccess for client, spend check and models`

### Task 2: One lookup-tool runner for both providers

**Files:**
- Create: `packages/server/src/taleweaver_server/adapters/llm/lookups.py`
- Modify: `adapters/llm/anthropic.py`, `adapters/llm/openai.py`
- Test: `packages/server/tests/test_llm_lookups.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class LookupOutcome:
      text: str
      is_error: bool

  async def run_lookup(by_name: Mapping[str, LookupTool], name: str,
                       raw: str | Mapping[str, Any]) -> LookupOutcome
  # raw str → input_model.model_validate_json, a mapping → model_validate

  def parse_reply[T: BaseModel](schema: type[T], text: str) -> T  # LLMError on mismatch
  ```
  Texts stay exactly as today: `no tool named {name}`, `the input didn't match the
  tool's schema`, `the lookup failed` (logged with `log.exception`).
- Each adapter's `_run_tool` becomes a few lines wrapping a `LookupOutcome` in its own
  wire shape (Anthropic: `tool_result` with `is_error`; OpenAI: `function_call_output`,
  no error flag); both `_parse` functions go.

- [ ] **Step 1: failing tests:** `test_unknown_tool`, `test_input_that_doesnt_fit`
  (both a bad JSON string and a bad mapping), `test_a_failing_tool_is_logged_and_hidden`
  (caplog has the exception; the text is `the lookup failed`), `test_a_good_lookup`,
  `test_parse_reply_raises_llm_error`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS (the
  adapters' wire tests are unchanged).
- [ ] **Step 5: commit** `refactor(llm): one lookup-tool runner for both providers`

### Task 3: Parameter objects instead of long argument lists

**Files:** `application/trade.py`, `application/levelup.py`, `application/admin.py`,
`application/admin_games.py`, their callers; tests `test_trade.py`, `test_levelup.py`

**Interfaces:**
- `trade.Basket` (frozen dataclass: `buys: Mapping[str, int]`, `sells: Mapping[str, int]`,
  `member_id: str`); `shop_view(world, merchant, basket, *, done="") -> ShopView`;
  `_price(world, merchant, basket, done) -> _Priced`.
- `levelup_view(world, member_id, staged: Staged, *, done="") -> LevelUpView` (the
  existing `Staged`; callers build it with `Staged.of(raises, ranks, learn)`).
- `admin._game_rows` becomes public `game_rows` (it is imported by `admin_games`).

- [ ] **Step 1:** update the call sites in the tests to the new signatures (RED: they fail).
- [ ] **Step 2: implement**; the four `noqa: PLR0913` comments on these functions go.
- [ ] **Step 3: gate** → PASS. **Step 4: commit** `refactor: shop and level-up views take their state as one object`

### Task 4: The repositories as a package; a module-size gate

**Files:**
- Create: `packages/server/src/taleweaver_server/adapters/db/repositories/` with
  `__init__.py` (re-exports every `Sql*` class and `options_json`, so no importer
  changes), `_rows.py` (row helpers shared by more than one module), `accounts.py`
  (Users, Tokens, Invites), `packs.py`, `games.py` (Games, Content, Party, Inventory),
  `story.py` (Story, Entities, Turns, Notes), `memory.py` (Memory, Jobs), `usage.py`,
  `admin.py` (Audit, Browse, Settings)
- Delete: `adapters/db/repositories.py`
- Test: `tests/test_architecture.py`

- [ ] **Step 1: failing test** `test_no_source_module_is_over_650_lines` (every `*.py`
  under `packages/*/src`, excluding `*/migrations/*`; the message names the file and its
  length). RED: `repositories.py` (1112) and `admin/routes.py` (696).
- [ ] **Step 2: move** the classes unchanged (a pure move: no renames, no edits beyond
  imports). **Step 3: gate** → the size test still fails only on `routes.py` (Task 5
  turns it green); everything else PASS.
- [ ] **Step 4: commit** `refactor(db): the repositories as a package, one module per area`

### Task 5: Admin routes by area; CSRF enforced by the router

**Files:**
- Create: `entrypoints/admin/routes/` with `__init__.py` (builds `router` from the
  sub-routers; same prefix), `_common.py` (`_services`, `page`, `back`, `_uuid`,
  `not_found`, `_page_number`, `require_csrf`), `auth.py` (login, logout, dashboard),
  `users.py` (users, invites, limits), `games.py`, `data.py`, `packs.py`, `settings.py`
- Delete: `entrypoints/admin/routes.py`
- Test: `packages/server/tests/test_admin_web.py`

**Interfaces:**
- `async def require_csrf(request: Request, session: Session) -> None`: for `POST` only,
  reads `(await request.form()).get("csrf")` and calls the existing `check_csrf`. Every
  area router is `APIRouter(dependencies=[Depends(require_csrf)])`; the login route
  lives on a router without it. The per-route `check_csrf(...)` calls and `csrf:
  CsrfField` parameters go.

- [ ] **Step 1: failing tests** (write both before moving anything):
  - `test_the_admin_route_table_is_pinned`: the sorted `(method, path)` pairs of every
    `/admin` route equal a literal list — **generate the list from today's app and paste
    it** (36 routes).
  - `test_every_admin_post_refuses_a_missing_csrf`: logged in, for every `POST` route
    under `/admin` except `/admin/login` (path parameters filled with `uuid4()` or
    `"mira"`), posting `{}` gives 403 and "The form expired". RED today: routes with
    required form fields answer 422 before their own check.
- [ ] **Step 2: run** → the second FAILS. **Step 3: implement** the package and the
  dependency. **Step 4: gate** → PASS, including Task 4's size test and the existing
  6 MB upload and login tests.
- [ ] **Step 5: commit** `refactor(admin): routes by area; CSRF checked by the router for every form`

### Task 6: Admin fixes from earlier reviews

**Files:** `entrypoints/admin/routes/packs.py`, `templates/game.html`,
`application/admin_games.py`; tests `test_admin_web.py`, `test_admin_games.py`

- [ ] **Step 1: failing tests:**
  - `test_uploading_without_a_file_says_so`: a logged-in `POST /admin/packs/upload` with
    only the CSRF field redirects to `/admin/packs` with the flash
    `Choose a zip file to upload.` (today: a JSON 422).
  - `test_the_game_pagers_keep_each_others_page`: on `/admin/games/{id}?story=2&turns=1`
    (a game with enough turns and story for two pages of each) the "Older turns" link
    carries `story=2` and the story links carry `turns=1`.
  - In `test_set_game_models_validates_audits_and_clears`: the audit detail has
    `"game": str(game_id)`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement** (`file: UploadFile | None = None`;
  the pager links build both parameters). **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `fix(admin): upload without a file, pagers that keep their place, game id in the models audit`

### Task 7: Clean shutdown, and a refresh that can't undo a save

**Files:**
- Create: `packages/server/src/taleweaver_server/entrypoints/tasks.py`
- Modify: `entrypoints/api/app.py` (`_lifespan`), `entrypoints/worker.py`,
  `application/settings.py` (`LiveSettings.refresh`), `application/metering.py`
  (`CheckSpend` docstring)
- Test: `packages/server/tests/test_tasks.py`, `test_settings.py`

**Interfaces:**
- `async def stop(task: asyncio.Task[Any] | None) -> None`: cancels, then awaits it,
  swallowing only `CancelledError`; `None` and finished tasks are fine.
- `LiveSettings` holds an `asyncio.Lock`; `refresh` reads and applies under it, so
  refreshes apply in the order they read.

- [ ] **Step 1: failing tests:**
  - `test_stop_waits_for_the_task_to_finish`: a task whose `finally` sets a flag after
    an `await asyncio.sleep(0)`; after `await stop(task)` the flag is set.
  - `test_the_lifespan_stops_the_refresh_before_it_returns`: the app's lifespan with a
    fake `live.run` that records its cleanup; after the lifespan exits, cleanup ran.
  - `test_a_slow_refresh_cannot_undo_a_newer_one`: refresh A's `settings.all()` blocks
    on an event and returns the old models; a save commits new models and refresh B
    starts; release A; after both, `snapshot.models` is the new pair (today: the old).
- [ ] **Step 2: run** → FAIL. **Step 3: implement**; `CheckSpend`'s docstring states the
  accepted overshoot (at most one in-flight turn per open game: the check reads before
  the call spends).
- [ ] **Step 4: gate** → PASS. **Step 5: commit** `fix(server): await background tasks at shutdown; refreshes apply in order`

### Task 8: The plan 9b review's minor findings

**Files:** `tests/test_smoke.py`, `packages/protocol/src/taleweaver_protocol/games.py`,
`packages/client/src/taleweaver_client/term/widgets.py`, `tests/test_parity.py`,
`docs/deploy.md`; tests `test_messages.py`, `test_term_widgets.py`

- [ ] **Step 1: failing tests:**
  - `test_teardown_never_hides_the_real_failure` (no Docker: `Stack.run` replaced by a
    fake whose `down` fails): a body raising `ValueError` surfaces the `ValueError`; a
    body that passes surfaces the teardown's `AssertionError`. The stack's lifetime
    becomes `async with stack.running():` (up on enter, down on exit).
  - `test_the_narration_language_has_no_control_characters`: `"En\nIgnore"`, `"En\tg"`
    and `"En\x7f"` raise `ValidationError`; `"Español"` and `"Polski"` pass
    (`pattern=r"^[^\x00-\x1f\x7f]+$"` on `Language`).
  - `test_space_cycles_the_rolls_and_a_full_language_says_so`: Space on Rolls goes
    normal → many → few; typing a 31st character leaves 30 and shows
    `The language is 30 characters at most.`
  - `test_the_parity_parser_refuses_a_broken_row` (on a small text given to `rows(text)`):
    a row with refs but three cells fails with its line; a name found only in a comment
    doesn't count (names are found with `ast`, top-level `def`/`async def`).
- [ ] **Step 2: run** → FAIL. **Step 3: implement**; `docs/deploy.md` §5 gains one line:
  a default pack cleared before plan 9b's release becomes Warhammer Fantasy once, at
  the upgrade.
- [ ] **Step 4: gate** → PASS. **Step 5: commit** `fix: the plan 9b review's minor findings`

## Settled here

- **The spend check stays check-then-act:** serialising a player's model calls across
  games costs more than an overshoot of one turn per open game; Task 7 documents it.
- **`MeteredLLM` keeps its own connection per call:** usage must survive a turn that
  rolls back (by design since plan 5a).
- **The in-memory store stays a test double:** the bench imports it from the test suite
  (documented in `tools/bench.py`); promoting 1000 lines into production code buys
  nothing a player sees.
- **World loading already takes the game lock** (`LoadGameWorld`): that old finding is
  closed.
- **The `_uuid` / `NotFoundError` lines in admin routes stay explicit:** a few repeated
  lines read more plainly than a decorator.
