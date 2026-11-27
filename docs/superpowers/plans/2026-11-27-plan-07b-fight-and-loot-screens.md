# Plan 7b: The Fight and Loot Screens — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A player can fight in the terminal client.
- When the game master starts a fight, a full-screen **fight screen** opens over the
  play screen. It shows:
  - the turn order
  - the party and the foes, with HP bars, MP, statuses and the weaknesses learned so far
  - the fight's log
  - the choices of the party member whose turn it is, in three tabs (Actions, Abilities,
    Items)
- The player picks with the arrow keys and Enter, or a digit. The foes' turns come back
  in the next screen.
- When the fight ends, the screen shows the outcome. Enter closes it.
- After a win with something to show, a **loot screen** lists what was won: each item
  with what it does, and the coin.
- The aftermath narration is in the story underneath when the screens close.
- A reconnect mid-fight brings the screen back exactly where the fight is.

**Architecture:** Milestone 7 has four plans: 7a (fights on the server, merged), **7b
(this plan: the screens)**, 7c (shops and haggling) and 7d (gear, level-up and camp).
- **The server** (Task 1) fills in what a screen needs and the 7a view left out:
  - status stacks and learned weaknesses
  - choice groups and details
  - the turn order by id
  - the boss's latest line
  - a capped log
  - "→ all foes" labels
  - a `LootView` sent after a win
  This is protocol 1.4. Every new field has a default, so it is additive.
- **The client** (Tasks 2–3):
  - `ui/fight.py` renders a `FightView` and turns keys into a pick.
  - `ui/loot.py` renders a `LootView`.
  - `PlayScreen` routes `ScreenState`s: it opens, updates and closes the screens, and
    sends `ScreenIntent`s. Screens never open each other (spec §12).
- The client still computes nothing. Every number, label and line comes from the view.

**Tech Stack:** Textual 8 (`Screen`, `OptionList`, `RichLog`, `Static`), Rich,
`taleweaver-protocol` 1.4. Tests: pure render tests, Textual's pilot against
`FakeConnection`, and one real-server pilot fight.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §9 (the timeline fight screen, the player picks for party members, the loot screen
  after a win)
- §11 (`ScreenState`/`ScreenIntent`, thin client)
- §12 (modal screens that the play screen routes, keys that avoid Windows Terminal's,
  reconnect)

## Global Constraints

- **Imports:** the client imports only `taleweaver_protocol`, httpx, websockets, Textual
  and Rich. The confinement test enforces this.
- **Keys:** these are free in Windows Terminal: `↑`/`↓`, `←`/`→`, `Tab`, `Enter`,
  `Escape` and the digits `1`–`9`. No `Ctrl+Tab`, `Ctrl+Shift+…` or `Alt+Enter`.
- **Thin client:**
  - The client shows `FightView` and `LootView` fields as they come.
  - A pick sends `ScreenIntent(screen="fight", choice=<index>, step=<view.step>)`.
  - The client never works out legality, damage or order.
- **Protocol 1.4 is additive over 1.3:**
  - New fields have defaults.
  - A 1.3 client skips the loot `ScreenState`, since it skips unknown messages.
  - `PROTOCOL_VERSION = "1.4"`.
- **One pick in flight:** after a pick, the fight screen ignores picks until the next
  `FightView` or an error arrives. The server's step token is the backstop.
- **Copy** (exact strings):
  - outcome banners: `"Victory"`, `"Defeat"`, `"You got away"`
  - the line under them: `"Enter: continue"`
  - Escape during a fight: `"Finish the fight first."`
  - a reconnect that finds the fight over: `"The fight is over."`
  - the help line: `"↑↓ choose · Enter act · Tab ←→ actions/abilities/items · 1–9 pick"`
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Keys while waiting.** A double Enter, or a digit pressed while a pick is with the
   server, sends one intent. Keys come back with the next view or an error, never
   earlier.
2. **Reconnect mid-fight.**
   - An open fight screen updates from the `ScreenState` sent on connect, and the log
     keeps its earlier lines.
   - If the fight ended while the player was away (the first `StatusLine` after a
     reconnect comes with no fight screen before it), the screen closes and the story
     says "The fight is over."
3. **Errors on the fight screen.** `bad_intent` (out of date, not a choice) and
   `turn_failed` show on the fight screen, and the choices work again. Nothing is lost
   in the story either.
4. **The ending's order.**
   - The final fight screen comes first, then the loot screen, then the aftermath.
   - Narration streaming while a screen is open lands in the story underneath.
   - The play screen's busy state ends with the aftermath's `TurnDone`.
   - A defeat or flight opens no loot screen.
5. **A crowded fight in a small terminal.** At 80×24, with four party members and six
   foes, the choices and the actor stay visible, and the panels scroll rather than push
   the choices off screen.

---

### Task 1: Protocol 1.4 — what the screens need, and the loot view

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py`, `version.py`,
  `__init__.py`
- Modify: `packages/server/src/taleweaver_server/application/fight.py`.
  - The view details, the loot view, and sending the loot screen.
- Modify: `application/views.py`.
  - It gains `item_rows(item, registry)`, moved from `knowledge.item_text`, which now
    calls it. `fight.py` must not import `knowledge` (cycle).
- Modify: `application/brain/game_master.py`, which sends the loot screen after a fight
  that ended inside its turn.
- Modify: `application/brain/resolve.py`, which refuses `start_combat` in the opening.
- Modify: `application/brain/fight_story.py`, which caps a boss's line at 120
  characters.
- Test: `packages/protocol/tests/test_messages.py`, `test_version.py`,
  `packages/server/tests/test_fight.py`, `test_resolve.py`, `test_play_ws.py`,
  `pack_builders.py` (test content)

**Interfaces (protocol 1.4, all additive):**
- `FightCombatant`:
  - `statuses` now reads `"Bleeding ×2"` when there are stacks.
  - It gains `known: list[str] = []`: the learned affinities of enemies, such as
    `"weak: Fire"` (source names), for `weak`, `resist`, `immune` and `absorb`.
- `FightChoice` gains:
  - `group: Literal["actions", "abilities", "items"] = "actions"`. Attacks, defend and
    flee are actions.
  - `detail: str = ""`:
    - for an ability: its cost and description, joined with `" · "`, for example
      `"4 MP · cooldown 2 · Strikes every foe"`
    - for an item: `"2 left"`
    - otherwise `""`
- `FightView` gains:
  - `kind: Literal["fight"] = "fight"`
  - `turn_order: list[str] = []`: combatant ids in the same order as `next_up`
  - `taunt: str = ""`: the boss's latest shouted line, as logged
  - `log` holds at most the last 30 lines.
- **Labels:** targets that are every living foe (two or more) read `"<name> → all foes"`.
  Every living ally reads `"<name> → all allies"`. Others keep `"<name> on A, B"`.
- `class LootItem(WireModel)`: `name: str`, `count: int`,
  `rows: list[tuple[str, str]]` (from `item_rows`).
- `class LootView(WireModel)`:
  - `kind: Literal["loot"] = "loot"`
  - `items: list[LootItem]`, in the order they dropped, each item once
  - `coins: int`, `currency: str`
- `ScreenState`:
  - `screen: Literal["fight", "loot"]`
  - `view: FightView | LootView`, discriminated on `kind`
  - A validator requires `screen == view.kind`.
- **Server:**
  - After a victory with loot or coin, a `ScreenState(screen="loot")` follows the final
    fight screen, before the aftermath. This holds both in `FightService.act` and in
    `take_turn`'s fight that ended at its start.
  - `fight_loot(end, registry, currency) -> LootView | None` returns `None` for anything
    but a victory with loot or coin.
- **Resolver:** `start_combat` in the opening (turn 0) is dropped with `"no fight in the
  opening scene"`. This was a 7a deferred minor: a fight started there was never told.

- [ ] **Step 1: Write the failing tests.**
  - **Protocol:**
    - The 1.4 version test.
    - A `ScreenState(screen="loot", view=LootView(...))` round-trips.
    - `ScreenState(screen="fight", view=LootView(...))` is a validation error.
    - A 1.3-shaped fight `ScreenState`, without the new fields, still parses.
  - **Test content:** `pack_builders.py` adds:
    - `cleave`: `target: all_enemies`, slash damage 3, cost `{mp: 2, cooldown: 2}`, with
      a description
    - `stun`: a status with `skip_turn: true`
    - `howler`: a creature whose ability applies `stun`
  - **`test_fight.py`:**
    - `test_choices_are_grouped_and_detailed`: Mira, given `cleave` by a sheet edit,
      against two wolves. The groups are `["actions", "actions", "abilities", "items",
      "actions", "actions"]`, and the labels end with `"Cleave → all foes"` and
      `"Use Potion on Mira"`. The cleave detail starts `"2 MP · cooldown 2"`, the potion
      detail is `"2 left"`, and `turn_order` matches `next_up` by name.
    - `test_stacks_known_weaknesses_and_the_log_cap`:
      - A combatant with 2 stacks shows `"… ×2"`.
      - After a fire hit on a fire-weak foe, it shows `known == ["weak: Fire"]`.
      - A 40-line log shows 30.
      Build the engine state by hand with `rebuild`, then call `fight_view`.
    - `test_replay_holds_through_cooldowns_and_stuns`: against the howler, pick cleave
      and then defend for 6 picks. `rebuild` equals a live engine, as in 7a's replay test.
    - `test_a_won_fight_sends_the_loot_screen_before_the_aftermath`: the sink gets the
      final fight `ScreenState`, then the loot one (Potion ×1, 5 gold), then the
      aftermath blocks.
    - `test_a_lost_fight_sends_no_loot`
    - `test_a_long_battle_cry_is_cut`: a 300-character line from the tactician is stored
      and shown at 120 characters.
  - **`test_resolve.py`:** `test_no_fight_in_the_opening`.
  - **`test_play_ws.py`:** the 7a victory test now expects
    `fight screen → loot screen → narration_chunk… → story… → turn_done → status`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(fight): protocol 1.4 — choice groups, known weaknesses, turn order, loot view"`

---

### Task 2: The fight screen and the loot screen (client widgets)

**Files:**
- Create: `packages/client/src/taleweaver_client/ui/fight.py` and `ui/loot.py`
- Test: `packages/client/tests/test_fight_screen.py` (new)

**Interfaces:**
- **Pure renderers in `ui/fight.py`** (no Textual), each returning `rich.text.Text`:
  - `hp_bar(hp, max_hp, width=10) -> str`: `█` for the filled part and `░` for the rest.
    At least one `█` while `hp > 0`, and none at 0.
  - `render_turn_order(view) -> Text`:
    - It starts `"Turn order  "`, and names are joined with `" › "`.
    - The first name is prefixed `"▶"` when `view.actor` is non-empty and equals it.
    - Party names are styled `"cyan"`, enemies `"red"`, and the current one
      `"bold reverse"`.
  - `render_side(view, side) -> Text`: one block per combatant, for `"party"` or
    `"enemy"`.
    - The first line is the name, plus `" ★"` for a boss, then the HP bar,
      `"HP 30/44"` and, when `max_mp > 0`, `"MP 5/11"`.
    - The second line holds the statuses in `[...]` and the known weaknesses, dim, and
      is left out when both are empty.
    - A fallen combatant shows `"down"` instead of the bar and is dim.
  - `group_choices(view) -> dict[str, list[FightChoice]]`: the three groups in order,
    each keeping the server's order.
  - `OUTCOMES = {"victory": "Victory", "defeat": "Defeat", "fled": "You got away"}`
- **`class FightScreen(Screen[None])`:**
  - Constructor: `FightScreen(view: FightView, pick: Callable[[int, int], Awaitable[None]])`.
    `pick(choice, step)` is the play screen's sender.
  - Layout, top to bottom:
    - a header line: `"⚔ Fight · {rating}"`, then the taunt on its own line if any
    - the turn order
    - party and foes side by side; they stack below 100 columns, and each scrolls
    - a `RichLog` of the fight
    - the tab bar `Actions · Abilities · Items` (current one reversed)
    - an `OptionList` of the current group, showing `label` and then `detail` dimmed
    - a notice line
    - the help line
  - `update_view(view)`:
    - It redraws everything and appends `view.log` to the `RichLog`.
    - Lines already shown are not repeated: the client keeps the count of lines seen for
      the current `step`. A new step's log is all new.
    - It ends any waiting and clears the notice.
    - It keeps the current tab, or goes back to Actions when that tab is now empty.
  - `show_error(text)`: the notice shows the text in red, and waiting ends.
  - `set_waiting(text="…")`: picks are ignored, and the notice shows `text` dim.
  - **Keys:**
    - `↑`/`↓` move within the list. `Enter` picks the highlighted option.
    - `1`–`9` pick the nth option of the current tab (no-op past the end).
    - `Tab` and `→` go to the next tab, `←` to the previous one.
    - `Escape` shows `"Finish the fight first."` until the fight is over.
    - Once `view.outcome` is set:
      - The lists are replaced by the banner (`OUTCOMES`) and `"Enter: continue"`.
      - `Enter` or `Escape` dismisses the screen.
    - Picking calls `set_waiting()` and then `pick(choice.index, view.step)`. It never
      picks while waiting.
- **`class LootScreen(Screen[None])`** in `ui/loot.py`:
  - Constructor: `LootScreen(view: LootView)`.
  - It shows a title `"Loot"`, a coin line `"+{coins} {currency}"` when coins, and per
    item a bold `"{name}"` (with `" ×{count}"` when more than one) followed by its rows
    as `label  value`. It ends with `"Enter: continue"`.
  - `Enter` or `Escape` dismisses it.

- [ ] **Step 1: Write the failing tests** in `test_fight_screen.py`.
  - **Pure:**
    - `test_hp_bar_edges`: 0/44 gives no `█`, 1/44 gives one `█`, 44/44 gives ten.
    - `test_turn_order_marks_the_actor`
    - `test_sides_show_boss_statuses_known_and_down`
    - `test_choices_grouped_in_server_order`
  - **Pilot** (a tiny `App` that pushes the screen, with a recording `pick`):
    - `test_enter_and_digits_pick_with_the_step`: `Enter` sends `(0, step)`. After
      `update_view`, `2` on the Abilities tab sends that tab's second option's index.
    - `test_one_pick_in_flight`: Enter, Enter, `3` record one pick. After `show_error`,
      a pick goes through again.
    - `test_tabs_cycle_and_skip_back_from_an_empty_tab`
    - `test_escape_refuses_until_the_outcome_then_closes`
    - `test_log_lines_are_not_repeated`: the same step twice adds nothing, and a new step
      appends.
    - `test_crowded_fight_fits_80x24`: four party members, six foes and twelve choices
      at size `(80, 24)`. The highlighted option and the actor's name are on screen
      (`app.screen.query_one(OptionList).region` lies within the screen).
    - `test_loot_screen_lists_items_and_coin_and_closes`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): the fight and loot screens"`

---

### Task 3: The play screen routes the screens

**Files:**
- Modify: `packages/client/src/taleweaver_client/ui/play.py`
- Modify: `packages/client/src/taleweaver_client/connection.py`. `send` accepts
  `ScreenIntent`.
- Test: `packages/client/tests/test_play_screen.py`, `tests/test_client_server.py`

**Interfaces:**
- **`PlayScreen._show(ScreenState)`:**
  - `fight`: if the open `FightScreen` exists and isn't dismissed, `update_view`. Else
    push `FightScreen(view, self._pick)`.
  - `loot`: if a `FightScreen` is open, keep the view as `_loot_waiting`. Else push
    `LootScreen(view)`.
  - When the `FightScreen` is dismissed (its `dismiss` callback), push the waiting
    `LootScreen`, if any.
- **`ErrorMessage` while a `FightScreen` is open:** the error also goes to its
  `show_error`. The story line stays as it is today.
- **`_pick(choice, step)`:**
  - It sends `ScreenIntent(screen="fight", choice=choice, step=step)`.
  - Not connected: the fight screen's `show_error("Not connected — one moment.")`.
  - A `ConnectionLostError` while sending is suppressed; the connection loop reconnects.
- **Reconnect:**
  - When the connection drops, an open fight screen shows `set_waiting("Reconnecting…")`.
  - After reconnecting, the first `StatusLine` closes an open fight screen when no fight
    `ScreenState` came before it on that connection, and the story says
    `"The fight is over."`. The server sends the screen before the status line on
    connect (7a).
- **Busy:** the turn that starts a fight ends with its `TurnDone` as today. The
  aftermath's `TurnDone` clears busy and shows suggestions as any turn does.

- [ ] **Step 1: Write the failing tests.**
  - **`test_play_screen.py`**, scripted `FakeConnection`s:
    - `test_a_fight_screen_opens_updates_and_sends_intents`:
      - A turn is followed by a fight `ScreenState`, so the `FightScreen` is on top.
      - Enter sends `ScreenIntent(choice=0, step=s)`.
      - A second state updates the same screen object.
    - `test_victory_then_loot_then_the_story`:
      - The script has the final fight screen, a loot screen, an aftermath chunk, a
        block, `TurnDone` and a status line.
      - Enter closes the fight screen and the loot screen is on top. Enter closes it.
      - The play screen's story shows the aftermath, and busy is cleared.
    - `test_a_defeat_opens_no_loot`
    - `test_bad_intent_shows_on_the_fight_screen`
    - `test_reconnect_mid_fight_updates_the_open_screen`: a connection lost, then a new
      connection with a fight state and a status line. The same screen object is
      updated, and its log keeps the old lines.
    - `test_reconnect_after_the_fight_ended_closes_it`: a new connection with only a
      status line closes the screen, and the story ends with `"The fight is over."`.
  - **`tests/test_client_server.py`:** `test_pilot_fights_against_the_real_server`.
    - A scripted GM whose turn plans `start_combat(wolf)`, against the real memory
      server, as the 6b pilot test does.
    - The pilot presses Enter on Actions (attacking the wolf) until the banner reads
      "Victory", then Enter twice to close the fight and loot screens.
    - The story then shows the aftermath narration and `"+1 Potion"`.

- [ ] **Step 2: Run them** → FAIL (time-box pilot waits so a missing screen fails
  instead of hanging).

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): fights in the play screen, with loot and reconnect"`

---

## Settled here

- **The loot screen shows what was won.** Loot is already in the bag (7a). In
  InfinityRoll, the loot screen is the gear screen in "found items" mode, where you wear
  or drink what dropped. 7d's gear screen therefore adds wear and drink to this screen.
  No intents are needed for it in 7b.
- **No typing during a fight.** The fight screen has no command line. Commands wait
  until the fight is over, since the fight screen already shows the party's numbers.
- **The client keeps the fight's log** for as long as the screen is open. The server's
  `log` is only what happened since the last choice, capped at 30 lines.
- **Main can be deployed again after this plan.** 7a's stranded-player ruling ends here.
