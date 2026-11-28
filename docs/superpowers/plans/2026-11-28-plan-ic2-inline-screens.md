# Inline client 2: the mechanic screens — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** fights, loot, shops, gear, level-up and camp work in the inline client, in place
under the story, with every behaviour today's Textual screens have.

**Architecture:** each screen is a small inline prompt_toolkit app (never full screen,
erased when done) that draws the server's view from Rich-rendered pieces and sends
intents. The play session routes between them: a `ScreenState` interrupts the prompt
(keeping what was typed), the screen runs, and the prompt comes back when it closes.
Story lines keep printing above an open screen. The Textual `ui/` screens are the
reference for behaviour (TaleWeaver's own code, deleted in IC3); their tests are ported.

**Tech Stack:** prompt_toolkit 3, Rich 15, asyncio, the protocol package.

**Spec:** `docs/superpowers/specs/2026-11-28-inline-client-design.md`.

## Global Constraints

- Everything IC1's Global Constraints say still holds (concepts only from InfinityRoll,
  confinement, never print a token, keys Windows Terminal intercepts are never used).
- The client computes nothing: every number, label, note and comparison is the server's.
  Intents carry the view's `step` (fights) or the whole basket/plan (shop, level-up).
- Screens never open screens: they hand a result back to the play session, which acts.
- No screen opens over a fight; a loot view during a fight waits until the fight screen
  closes; a screen closed while its request was out stays closed when the late answer
  comes (the `_dropping` rule of `ui/play.py`).
- A screen fits the terminal: at most `rows - 1` rows (one row left for the status line),
  its lists scrolling to keep the cursor in view; side by side from 76 columns, stacked
  below that.
- Copy that exists stays word for word (`Finish the fight first.`, `The fight is over.`,
  `Not connected — one moment.`, the shop's and level-up's "leave with a basket/plan?"
  questions, `We make camp and rest.`).
- Finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Output while a screen is open.** Story blocks, notices and errors that arrive while a
   screen is open print above it and the screen redraws intact below.
2. **Interrupting the prompt.** A screen that opens while the player is typing keeps the
   typed text; it is back in the line when the screen closes.
3. **Reconnect with a screen open.** The screen shows "Reconnecting…", ignores sending
   keys while waiting, and is updated (or told the fight is over) from the resent state.
4. **Escape timing.** A lone Esc closes or refuses within a tenth of a second (screens set
   a short escape timeout); arrow keys never read as Esc.
5. **Tiny terminals.** At 80×24 a crowded fight (4 heroes, 6 foes, 12 choices) shows the
   actor, at least 3 choices and the status line; below 76 columns panels stack.

---

### Task 1: The screen frame, the router, camp and loot

**Files:**
- Create: `packages/client/src/taleweaver_client/term/screens/__init__.py`,
  `screens/base.py`, `screens/camp.py`, `screens/loot.py`
- Modify: `term/prompt.py` (`interrupt()`, typed text kept), `term/play.py` (the router;
  the overlong-paste fix), `term/theme.py` (screen styles if needed)
- Test: `packages/client/tests/test_term_screens.py`, `test_term_play.py`

**Interfaces:**
- Produces:
  - `screens.base.InlineScreen[R]` (abstract): `__init__(io, theme)`; `async run() ->
    R | None` (the app runs until `close(result)`); `render(rows, columns) ->
    StyleAndTextTuples` (abstract); `keys() -> KeyBindings` (abstract); `update_view(view)`;
    `show_error(text)`; `set_waiting(text)` / `waiting: bool` (sending keys ignored while
    waiting; any new view clears it); `close(result=None)`; `invalidate()`. Escape
    timeout 0.05 s. The frame: a title rule (`── Shop · Harl ──`), the body, a notice
    line, a dim key-hint line.
  - `screens.camp.CampScreen(io, theme, view: CampView)` → result `("rest" | "gear" |
    "levelup", member_id) | None`
  - `screens.loot.LootScreen(io, theme, view: LootView)` → `"gear" | None`
  - `PlayPrompt.interrupt()`: ends the waiting `ask()` with `INTERRUPTED` (a sentinel) and
    keeps the typed text as the next `ask()`'s default.
  - `PlaySession` routes `ScreenState`: `CampView` → camp (never over a fight); `LootView`
    → loot (queued while a fight screen is open); fight/shop/gear/level-up come in Tasks
    2–4 (until then those kinds still print IC1's one line).

- [ ] **Step 1: Write the failing tests:**
  - `test_term_screens.py`:
    - `test_camp_rows` (each member: name, level, HP, MP, XP, points, `down`; the place
      and time; what can be used)
    - `test_camp_keys_hand_back_choices` (↓ then `g` → `("gear", second member's id)`;
      `l`, `r`; Esc → None)
    - `test_loot_lists_items_and_coin_and_closes` (`Loot`, `+5 gold`, `Potion ×2` with its
      rows, `Dagger` without `×`; Enter → None)
    - `test_loot_g_asks_for_gear`
    - `test_a_screen_fits_the_terminal` (rows 12 → the frame is at most 11 rows)
    - `test_waiting_ignores_sending_keys_and_a_view_clears_it`
  - `test_term_play.py` (FakePrompt grows `interrupt()`; screens are injected by a
    `screen_factory` so play tests drive fake screens):
    - `test_a_screen_interrupts_the_prompt_and_keeps_the_typed_text`
    - `test_camp_choices_route` (rest → `Action("We make camp and rest.")`; gear →
      `Command("gear", [id])`; levelup → `Command("levelup", [id])`)
    - `test_loot_g_sends_gear`
    - `test_a_screen_closed_while_waiting_stays_closed`
    - `test_story_prints_while_a_screen_is_open`
    - `test_an_overlong_paste_is_a_message_not_a_crash` (3000 characters → one red line,
      the session goes on)

- [ ] **Step 2: Run them** → FAIL.
- [ ] **Step 3: Implement.** The prompt comes back after a screen closes with the text it
  held. Screens print nothing themselves; play prints what the server sends.
- [ ] **Step 4: Run the whole gate** → PASS.
- [ ] **Step 5: Commit** `feat(client): inline screens — the frame, the router, camp and loot`

---

### Task 2: The fight screen

**Files:**
- Create: `term/screens/fight.py`
- Modify: `term/play.py` (fight routing)
- Test: `test_term_fight.py`, `test_term_play.py`

**Interfaces:**
- Produces: `FightScreen(io, theme, view: FightView, pick: Callable[[int, int],
  Awaitable[None]])` with `update_view`, `show_error`, `set_waiting`, `end(text)` (the
  connection ended for good: shows the text; Enter closes).
- Pure renderers in the same module: `hp_bar(hp, max_hp, width=10) -> str`,
  `render_side(view, side, theme) -> Text`, `render_turn_order(view, theme) -> Text`,
  `group_choices(view) -> dict[str, list[FightChoice]]` (as `ui/fight.py` does).

- [ ] **Step 1: Write the failing tests** (ported from `test_fight_screen.py` and the
  fight half of `test_play_screen.py`):
  - `test_hp_bar_edges`, `test_turn_order_marks_the_actor`,
    `test_sides_show_boss_statuses_known_and_down`, `test_choices_grouped_in_server_order`
  - `test_enter_and_digits_pick_with_the_step`, `test_one_pick_in_flight`,
    `test_tabs_cycle_and_skip_back_from_an_empty_tab`,
    `test_escape_refuses_until_the_outcome_then_closes`, `test_log_lines_are_not_repeated`,
    `test_crowded_fight_fits_80x24`
  - play: `test_a_fight_screen_opens_updates_and_sends_intents`,
    `test_victory_then_loot_then_the_story`, `test_a_defeat_opens_no_loot`,
    `test_bad_intent_shows_on_the_fight_screen`,
    `test_reconnect_mid_fight_updates_the_open_screen`,
    `test_reconnect_after_the_fight_ended_says_so`,
    `test_a_connection_ended_for_good_mid_fight_lets_the_player_out`,
    `test_a_status_line_before_the_fight_on_reconnect_keeps_the_fight`,
    `test_no_other_screen_over_a_fight`
- [ ] **Step 2: Run them** → FAIL.
- [ ] **Step 3: Implement.** Layout: the turn order line; foes and party side by side (76+
  columns) or stacked; the choice tabs (Actions/Abilities/Items) with the current
  reversed; the choices window; the log's newest lines (each line once per step, as
  today); the notice; the hint `1-9 pick · Enter act · Tab/←→ tabs`. The log also prints
  nothing into the story (the server's aftermath does).
- [ ] **Step 4: Run the whole gate** → PASS.
- [ ] **Step 5: Commit** `feat(client): the inline fight screen`

---

### Task 3: The shop and gear screens

**Files:**
- Create: `term/screens/shop.py`, `term/screens/gear.py`, `term/screens/card.py` (the
  item card both use: `about` rows, then `compare` rows coloured by better/worse as today)
- Modify: `term/play.py` (shop and gear routing, resync after a reconnect)
- Test: `test_term_shop.py`, `test_term_gear.py`, `test_term_play.py`

**Interfaces:**
- Produces: `ShopScreen(io, theme, view: ShopView, send: Callable[[ShopIntent],
  Awaitable[None]])` and `GearScreen(io, theme, view: GearView, send: Callable[[GearIntent],
  Awaitable[None]])`, each with `update_view`, `show_error`, `set_waiting`, `resync()`
  (after a reconnect: send a `look` with the current basket/member).

- [ ] **Step 1: Write the failing tests** (ported from `test_shop_screen.py`,
  `test_gear_screen.py` and the shop/gear half of `test_play_screen.py`):
  - shop: `test_column_rows`, `test_card_with_compare_rows`, `test_basket_line_forms`,
    `test_add_remove_and_switch_columns_send_looks_with_the_basket`,
    `test_haggle_pay_and_member_keys`, `test_escape_asks_first_with_a_basket`,
    `test_waiting_ignores_sending_keys`, `test_the_cursor_follows_the_item_after_an_update`
  - gear: `test_worn_and_bag_rows`, `test_card_names_what_the_change_does`,
    `test_enter_acts_per_row_and_column`, `test_member_keys_send_looks`,
    `test_waiting_ignores_keys_and_escape_closes`
  - play: `test_a_shop_state_opens_and_updates_the_shop_screen`,
    `test_bad_intent_shows_on_the_shop_screen`, `test_a_shop_resyncs_after_a_reconnect`,
    `test_a_gear_state_opens_the_gear_screen`, `test_loot_g_opens_gear`
- [ ] **Step 2: Run them** → FAIL.
- [ ] **Step 3: Implement.** Keys as today: shop ↑↓, ←→/Tab wares/bag, Enter/+ add, −
  remove, `h` haggle, `m` compare with the next member, `p` pay, Esc leave (asking first
  with a basket); gear ↑↓, ←→/Tab worn/bag, Enter acts, `[` `]` member, Esc close.
- [ ] **Step 4: Run the whole gate** → PASS.
- [ ] **Step 5: Commit** `feat(client): the inline shop and gear screens`

---

### Task 4: The level-up screen

**Files:**
- Create: `term/screens/levelup.py`
- Modify: `term/play.py` (level-up routing)
- Test: `test_term_levelup.py`, `test_term_play.py`

**Interfaces:**
- Produces: `LevelUpScreen(io, theme, view: LevelUpView, send: Callable[[LevelUpIntent],
  Awaitable[None]])` with `update_view`, `show_error`, `set_waiting`, `resync()`.

- [ ] **Step 1: Write the failing tests** (ported from `test_levelup_screen.py` and the
  play test): `test_section_rows`, `test_points_preview_and_problem`,
  `test_plus_minus_tab_and_save_send_the_plan`, `test_a_row_that_cannot_grow_says_why`,
  `test_escape_asks_first_with_choices`, `test_member_switch_clears_the_plan`,
  `test_a_long_section_follows_the_cursor`; play:
  `test_a_levelup_state_opens_the_levelup_screen`.
- [ ] **Step 2: Run them** → FAIL.
- [ ] **Step 3: Implement.** Keys as today: ↑↓, Tab section, Enter/+ stage, − unstage, `s`
  save, `[` `]` member (clears the plan), Esc cancel (asking first with choices).
  After this task no `ScreenState` prints IC1's "not in the inline client yet" line; that
  copy and its test go.
- [ ] **Step 4: Run the whole gate** → PASS.
- [ ] **Step 5: Commit** `feat(client): the inline level-up screen`

---

## Settled here

- **One branch, one merge.** IC1, IC2 and IC3 are built on `inline-client` and merged to
  main once, after IC3 makes the inline client the only one (the owner's choice).
- **Screens as small inline apps, not prompt_toolkit floats over the prompt.** One app at
  a time is simpler to test and to reason about (the prompt is interrupted, then
  resumed), and it is how the launcher's widgets already work.
- **The overlong-paste crash** (an action over 2 000 characters raised out of
  `parse_input` in IC1's play) is fixed in Task 1, with the Textual client's test ported.
