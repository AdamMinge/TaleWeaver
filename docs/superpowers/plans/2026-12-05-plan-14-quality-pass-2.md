# Plan 14: quality pass 2 — less repetition, smaller modules, the review backlog

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the same behaviour from cleaner code (tasks 1–5), then the deferred findings of
plans 10–13 that still apply, each fixed test-first (tasks 6–8).

**Architecture:** shared helpers replace code repeated across the client's form screens
and the server's screen services; the GM resolver becomes a package by kind of rule;
`PlaySession` hands story printing to a `StoryFeed`; test helpers move out of test modules.

**Tech Stack:** the workspace as is.

**Spec:** the review in this conversation (2026-12-05) and the deferred findings recorded
in the progress memory for plans 10–13; the architecture rules in `CLAUDE.md` and the
main spec stand.

## Global Constraints

- Tasks 1–5 change no behaviour: no drawn text, key, wire message or stored format
  changes; existing tests change only where an import path or signature they use moves.
- The layer, confinement and 650-line rules stand.
- `FightChoice.target_id` joins protocol 1.10 (merged but never released): no bump.
- Finish every task with the full `uv run pytest -q`, printing the FAILED lines.

## Review Focus

1. The form screens' waiting state after the refactor: a second key while a request is in
   flight is still ignored, and a lost request (an error) frees the screen.
2. Every resolver op is still registered after the split (the module's own `_MISSING`
   check runs at import).
3. A reconnect still prints only new story blocks, in order, after `StoryFeed` moves out.
4. Two starts of one scenario at once leave one test game (the lock).
5. No test module is imported by another test module any more.

---

### Task 1: The client's form screens share their machinery

**Files:** `term/screens/base.py`, `term/screens/columns.py` (new), `shop.py`, `gear.py`,
`levelup.py`, `fight.py`; tests `test_term_screens.py` (+ existing screen tests unchanged)

**Interfaces (produced):**
- `InlineScreen.dispatch(work: Awaitable[None], waiting: str = "…") -> None`: ignores
  the call while `self.waiting`; else sets waiting and keeps the task (no lost
  reference); the three form screens and the fight use it.
- `InlineScreen.mark(here: bool) -> Text`: the `❯ ` / `  ` cell in the chosen style.
- `Columns[K, L]` (`columns.py`): `cursor: dict[K, int]`, `focus: K`,
  `move(step)`, `current() -> L | None`, `keep(lines_of, key_of)` (after a new view: the
  cursor stays on the same item's key, else is clamped). Shop and gear use it.
- `confirm_leave(self, notice) -> bool` on the base: the first Esc with unsaved work shows
  the notice and returns False; the second returns True.

- [ ] **Step 1: failing tests:** `test_dispatch_ignores_a_second_request_and_keeps_the_task`,
  `test_columns_keep_the_cursor_on_the_same_item`, `test_confirm_leave_asks_once`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement**, and move shop, gear, level-up and
  fight onto them (their own copies go). **Step 4: gate** → PASS (every existing screen
  test unchanged). **Step 5: commit** `refactor(client): form screens share dispatch, columns and the leave check`

### Task 2: Server: one locked-world step, one rating, cleaner start-up

**Files:** `application/games.py` (`locked_world`), `trade.py`, `gear.py`, `levelup.py`;
`application/fight.py` (`rated`), `brain/resolve.py`, `application/sandbox.py`;
`entrypoints/serve.py`, `worker.py`; `packages/server/pyproject.toml`; protocol
`play.py` docstring; `docs/parity.md`

**Interfaces (produced):**
- `@asynccontextmanager async def locked_world(uow_factory, game_id, owner_id, error: type[DomainError]) -> AsyncIterator[tuple[UnitOfWork, GameWorld]]`:
  lock, load, and raise `error(closed_reason)` when the game is closed.
- `def rated(fight: PendingFight, registry: Registry, seed: int) -> PendingFight` in
  `fight.py` (with `RATING_RUNS`, `RATING_SEEDS`); the resolver and the sandbox call it.

- [ ] **Step 1: failing tests:** `test_locked_world_refuses_a_closed_game` (in
  `test_games.py`), `test_rated_fills_the_rating` (in `test_fight.py`),
  `test_startup_logs_instead_of_printing` (caplog on `serve._startup` with a fake
  bootstrap: the pack and admin lines are log records), and in `tests/test_packages.py`
  `test_the_server_declares_pyyaml`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement**; the three services use
  `locked_world`; the stale `/inv` mentions go. **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `refactor(server): one locked-world step and one fight rating; start-up logs`

### Task 3: Test helpers out of test modules

**Files:** new `packages/server/tests/play_ws_helpers.py`, `fight_helpers.py`,
`sandbox_helpers.py`, `settings_helpers.py`; `packages/client/tests/term_play_helpers.py`;
`tests/client_server_helpers.py`; rename `test_game_models_helpers.py` →
`game_models_helpers.py`; every importer updated

- [ ] **Step 1: failing test** `test_no_test_module_imports_another` in
  `tests/test_architecture.py` (parse every `test_*.py` with `ast`; no import of a module
  named `test_*`).
- [ ] **Step 2: run** → FAIL (17 imports). **Step 3: move** the shared helpers (pure
  moves). **Step 4: gate** → PASS. **Step 5: commit** `refactor(tests): helpers live in helper modules`

### Task 4: The resolver as a package

**Files:** `application/brain/resolve.py` → `application/brain/resolve/` with
`__init__.py` (`resolve`, `Resolution`, `Applied`, `OpRejectedError`, `resolves`, the
`_MISSING` check after importing every module), `_shared.py` (the helpers), `checks.py`,
`goods.py` (items, coin, XP, rewards), `world.py` (entities, attitude, reveal, places,
time, rest), `party.py` (companions, teaching), `encounters.py` (combat, shops)

- [ ] **Step 1:** the existing `test_resolve.py` and `test_game_master.py` are the
  safety net; add `test_every_op_has_a_resolver` (every `Operation` member of the plan's
  union is in the registry) — it passes before and after (it pins the split).
- [ ] **Step 2: move** (handlers unchanged). **Step 3: gate** → PASS.
- [ ] **Step 4: commit** `refactor(server): the resolver as a package, one module per kind of rule`

### Task 5: `PlaySession` hands the story to a `StoryFeed`

**Files:** `term/feed.py` (new), `term/play.py`; tests `test_term_feed.py`

**Interfaces:** `StoryFeed(printer: StoryPrinter, say: Callable[[RenderableType], None])`
with `begin_backlog()`, `take(block: StoryBlock) -> None` (backlog-aware, deduplicated by
seq), `flush() -> None` (the recent-turns cut and "… n earlier turns"), `last_seq: int`.
`PlaySession` keeps the connection, prompt and screens.

- [ ] **Step 1: failing tests:** `test_feed_prints_new_blocks_once_in_seq_order`,
  `test_feed_cuts_a_long_backlog_to_the_last_turns`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement and move.** **Step 4: gate** → PASS
  (`test_term_play.py` unchanged). **Step 5: commit** `refactor(client): the story feed leaves PlaySession`

### Task 6: Fight backlog (plan 13's findings)

**Files:** protocol `FightChoice.target_id`; server `fight_view._what`; client
`screens/fight.py`; tests `test_fight.py`, `test_term_fight.py`

- [ ] **Step 1: failing tests:** `test_choices_carry_the_target_id`;
  client `test_two_foes_with_one_name_show_their_own_hp` (lookup by `target_id`),
  `test_a_new_step_closes_the_target_step`, `test_long_target_names_keep_bars_aligned`,
  `test_a_fallen_target_says_so` (dim `fallen`),
  `test_one_target_kinds_act_at_once` (self, all foes, random: one choice each),
  `test_a_digit_while_waiting_moves_nothing`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `fix: fight targets by id; the target step's edges`

### Task 7: Test mode and server backlog (plans 10–11's findings)

**Files:** `application/sandbox.py` (a per-admin lock: `uow.lock_game(admin.id)`-style
advisory key), `brain/game_master.py` (refuses a sandbox game: `DomainError("No game
master in test mode.")`), `entrypoints/tasks.py` (`stop` lets the caller's cancellation
through: `asyncio.wait`), `entrypoints/admin/routes/_common.py` (close a form only the
dependency parsed), `trade.py`/`levelup.py` (`NO_BASKET`, `NOTHING_STAGED` immutable);
tests `test_sandbox_start.py`, `test_game_master.py`, `test_tasks.py`,
`test_admin_web.py`, `test_trade.py`; a docker test `test_start_scenario_in_postgres`

- [ ] **Step 1: failing tests:** `test_two_starts_at_once_leave_one_game` (two concurrent
  `execute` calls), `test_the_gm_refuses_a_test_game`,
  `test_stop_lets_the_callers_cancellation_through`,
  `test_a_form_parsed_by_the_csrf_check_is_closed`, `test_empty_states_are_immutable`,
  `test_start_scenario_in_postgres` (docker: build, replace, options round-trip).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `fix(server): test-mode edges and shutdown, forms and constants`

### Task 8: Client backlog (plans 10–12's findings)

**Files:** `term/widgets.py` (options-form notices clear on the next key),
`term/screens/camp.py` (names cut to fit; down rows aligned; an XP bar from `ratio`),
`term/screens/fight.py` (names cut by cells), `term/frame.py` (a top border keeps its
corner: the right text is cut first), `term/play.py` + `commands.py` (test mode says
"back to the scenarios"), `tests/test_parity.py` (indented rows count); tests in the
matching test files

- [ ] **Step 1: failing tests:** `test_option_notices_clear_on_the_next_key`,
  `test_camp_fits_long_names_and_draws_an_xp_bar`, `test_double_width_names_keep_bars_aligned`,
  `test_a_narrow_box_keeps_its_corner`, `test_test_mode_says_back_to_the_scenarios`,
  `test_the_parity_parser_reads_indented_rows`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `fix(client): small edges from the earlier reviews`

## Settled here

- **The first-command-lost-on-a-drop finding stays as is:** the player can type it; a
  resend would risk sending it twice.
- **`target_id` joins 1.10:** 1.10 is merged but no client or server was released with it.
