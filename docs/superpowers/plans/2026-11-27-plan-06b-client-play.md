# Plan 6b: The Client Play Experience — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The terminal client shows everything plan 6a's server sends:
- **The story:** rolls coloured by outcome, change lines and system lines each in their
  own style, and speakers in their own colours.
- **A status bar** with the hero, HP and MP (red when low), the purse, the day and hour,
  and the place.
- **A tabbed side panel:** Stats, Skills, Abilities, Gear, Inventory, Journal, Codex and
  Notes. `Tab` toggles it, `Alt+1`…`Alt+8` jumps to a tab, `←`/`→` switch tabs, and it
  refreshes after each turn. Other panels (`/look`, `/find`, `/help`…) show there too,
  under their own titles.
- **One client command registry** for the client's own commands (`/quit`, `/clear`) and
  for forwarding everything else to the server. `/help` merges both lists.

**Architecture:** This is the client half of milestone 6 (6a was the server).
- `ui/story.py` renders blocks.
- `ui/status.py` (new) renders a `StatusLine`.
- `ui/side_panel.py` (new) is a widget holding the eight tabs and a transient view.
- `commands.py` (new) replaces `input.parse_input`'s one-off `Local("quit")` with a
  registry.
- `PlayScreen` wires them together.

The thin client still computes nothing: it renders rows and numbers as the server sent
them.

**Tech Stack:** Textual 8, Rich, `taleweaver-protocol` 1.2. Tests use Textual's pilot
against `FakeConnection`, plus one real-server pilot test.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §9 (rolls in colours, change lines, dialogue colours, suggestions)
- §12 (play screen, side panel keys, slash command registry, reconnect)
- §11 (thin client)

## Global Constraints

- **Imports:** the client imports only `taleweaver_protocol`, httpx, websockets, Textual
  and Rich, never the server or engine. The confinement test enforces this.
- **Keys:** shortcuts must avoid keys Windows Terminal intercepts (§12). `Alt+1`…`Alt+8`,
  `Tab`, `Escape` and `←`/`→` are all free there. No `Ctrl+Tab`, `Ctrl+Shift+…` or
  `Alt+Enter`.
- **Old servers:** a 1.1 server that never sends `StatusLine` or tones still renders.
  The bar falls back to the hero name and game title, and untoned rolls use the plain roll
  style.
- **Panel rows:** a row with an empty value is a heading (6a's ruling), rendered bold.
  Every other row is `label  value`, with labels padded to the widest label.
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Typing versus keys.** Arrow keys switch tabs only when the input line is empty.
   Otherwise they move the cursor. `Escape` with text typed does nothing to the panel.
   Digits typed in the input are never taken as `Alt+digit`.
2. **Stale data.**
   - After a turn, the open tab refetches, so its numbers match the status bar.
   - After a reconnect, the open tab refetches.
   - A panel that arrives for a closed tab is kept for when it opens, without forcing the
     side panel open.
3. **Unknown panel ids** (`look`, `find`, `debug`, and future ones) show as a transient
   view under their own title. They are never lost and never crash the screen.
4. **Narrow terminals.** At 60 columns the side panel still opens: it takes up to half the
   width, the story re-wraps (5b's `StoryLog`), and long values wrap rather than clip.
5. **Busy and suggestions.** Picking a numbered suggestion while busy is held, as typed
   actions are (5b). Suggestions are cleared once acted on, so a stale number never maps
   to an old move.

---

### Task 1: Story colours and the status bar

**Files:**
- Modify: `packages/client/src/taleweaver_client/ui/story.py`
- Create: `packages/client/src/taleweaver_client/ui/status.py`
- Modify: `packages/client/src/taleweaver_client/ui/play.py`. `#status` renders the
  latest `StatusLine` plus a transient state such as "thinking…" or "reconnecting…".
- Test: `packages/client/tests/test_story.py`, `test_status.py` (new),
  `test_play_screen.py`

**Interfaces:**
- **In `story.py`:**
  - `TONE_STYLE = {"good": "green", "mixed": "yellow", "bad": "red"}`
  - A roll uses `TONE_STYLE[tone]`, or no colour when untoned.
  - `change` lines are `cyan`, `system` lines `dim italic`, and `player` lines `bold`.
- **`render_status(status: StatusLine | None, title: str, extra: str = "") -> Text`** in
  `status.py`:
  - `"{hero} L{level} · HP {hp}/{max_hp} · MP {mp}/{max_mp} · {coins} {currency} · Day {day}, {hour:02d}:00"`
  - `" · {place}"` is added when the place is non-empty, then `" · {extra}"` when given.
  - HP is red when `hp * 4 <= max_hp` (25% or less), and MP is blue when it's 0.
  - With no status yet: `"{title}"` plus `" · {extra}"`.
- **`PlayScreen`:**
  - It keeps `self._status: StatusLine | None`.
  - `_set_status(extra)` renders through `render_status`.
  - A `StatusLine` message replaces `self._status`.

- [ ] **Step 1: Write the failing tests.**
  - In `test_story.py`:
    - `test_rolls_are_coloured_by_tone`: the three tones give `green`, `yellow` and
      `red` in the span styles, and an untoned roll has no colour.
    - `test_change_and_system_styles`.
  - In `test_status.py`:
    - `test_status_line_text_and_low_hp`: 10/44 HP is red, the place is shown, and the
      extra comes last.
    - `test_status_without_a_status_line_shows_the_title`.
  - In `test_play_screen.py`:
    - `test_status_bar_follows_status_lines`: a `StatusLine` arrives, then another with
      fewer HP, and the bar shows the second.
    - While busy the bar ends with `"thinking"`, and after `TurnDone` it doesn't.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): rolls in their colours and a status bar"`

---

### Task 2: The client command registry

**Files:**
- Create: `packages/client/src/taleweaver_client/commands.py`
- Modify: `packages/client/src/taleweaver_client/input.py`, `ui/play.py`
- Test: `packages/client/tests/test_commands.py` (new), `test_input.py`,
  `test_play_screen.py`

**Interfaces:**
- `@dataclass(frozen=True) class LocalCommand`:
  - `name: str`, `aliases: tuple[str, ...]`, `usage: str`, `help: str`
  - `run: Callable[[PlayScreen, list[str]], Awaitable[None]]`
- `LOCAL_COMMANDS`:
  - `quit` (aliases `q`, `exit`) leaves to the games list.
  - `clear` clears the story view. The stored story is untouched; a reconnect replays only
    what's new.
- `parse_input(text, suggestions)` now returns `Send | RunLocal | None`, where
  `RunLocal(command, args)`:
  - A `/name` that matches a local command or alias, case-insensitively, gives
    `RunLocal`.
  - Any other `/name args` gives `Send(Command(...))`.
  - A number picks a suggestion, as before.
  - Plain text is an `Action`.
- **`/help`:** the client forwards it. When the server's `help` panel arrives, `PlayScreen`
  appends one row per local command (usage, help), so the list is complete.
- **Suggestions:** they are cleared when an `Action` is sent, whether typed or picked by
  number. A number typed with no suggestions showing is sent as text.

- [ ] **Step 1: Write the failing tests.**
  - `test_local_commands_and_aliases`: `/Q` and `/exit` give `RunLocal(quit)`, `/clear`
    gives `RunLocal(clear)`, and `/journal` gives `Send(Command("journal", []))`.
  - `test_help_panel_gets_the_local_commands`: the screen shows `/quit` and `/clear` rows
    after a server `help` panel.
  - `test_clear_empties_the_story_view`
  - `test_suggestions_are_cleared_once_acted_on`: after picking `1`, a second `1` (with no
    new `TurnDone`) is sent as the text `"1"`.
  - `test_a_suggestion_picked_while_busy_is_held`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): a command registry for the client's own commands"`

---

### Task 3: The tabbed side panel

**Files:**
- Create: `packages/client/src/taleweaver_client/ui/side_panel.py`
- Modify: `ui/play.py`. `#panel` becomes a `SidePanel`; the bindings and routing change.
- Test: `packages/client/tests/test_side_panel.py` (new), `test_play_screen.py`,
  `tests/test_client_server.py`

**Interfaces:**
- `TABS = ("stats", "skills", "abilities", "gear", "inventory", "journal", "codex", "notes")`,
  with labels `Stats … Notes`.
- **`class SidePanel(Widget)`:**
  - `current: str`: a tab id, or `"view"` for a transient panel
  - `show(panel: Panel) -> bool`: stores it under its tab, or as the transient view. It
    returns whether it's now the visible content.
  - `select(tab: str) -> None`
  - `next_tab(step: int) -> str`, which wraps
  - `render_rows(panel) -> Text`: headings bold, labels padded, values wrapped
  - A one-line tab bar at the top shows `1 Stats  2 Skills …`, with the current tab
    highlighted. A transient view shows its own title instead.
- **`PlayScreen` bindings:**
  - `Tab` toggles the side panel. Opening it with nothing fetched yet fetches the current
    tab, which is Stats at first.
  - `Alt+1`…`Alt+8` open the side panel on that tab and send `Command(name=tab)`.
  - `Left` / `Right` switch tabs and fetch, only while the input line is empty and the
    side panel is shown.
  - `Escape` hides it when the input is empty (as now).
- **Routing:**
  - A `Panel` whose id is in `TABS` updates that tab. Any other id becomes the transient
    view.
  - If the panel answers the player's own command, the side panel opens on it.
  - If it answers one of the client's quiet refreshes (below), it only updates the stored
    content and never opens the side panel.
  - The next `Alt`, arrow or `Tab` key leaves a transient view and returns to the tabs.
- **Refresh:**
  - After `TurnDone`, if the side panel is open on a tab, the client sends
    `Command(name=current)`.
  - After a reconnect, the open tab is refetched too.
  - The client marks these as quiet requests, so their replies don't pop the panel. The
    next Panel with that id is treated as quiet.
- **Width:** `#panel` is `width: 40; max-width: 50%`.

- [ ] **Step 1: Write the failing tests.**
  - In `test_side_panel.py` (unit, no app):
    - `test_heading_rows_are_bold_and_labels_padded`
    - `test_tabs_wrap`
    - `test_unknown_panel_is_a_transient_view`
  - In `test_play_screen.py`:
    - `test_alt_numbers_open_and_fetch_tabs`: `alt+6` sends `Command("journal")`, and the
      journal panel shows under the Journal tab.
    - `test_arrows_switch_tabs_only_with_an_empty_input`: with `"go n"` typed, `right`
      moves the cursor and sends nothing.
    - `test_open_tab_refreshes_after_a_turn_without_popping_up`: after `TurnDone` the open
      tab is refetched. When the side panel is closed, nothing is sent.
    - `test_look_shows_as_a_view_and_tabs_come_back`
    - `test_narrow_terminal_panel_takes_at_most_half`: at `size=(60, 30)` the side panel's
      width is 30 columns or less.
  - In `tests/test_client_server.py`, `test_pilot_tabs_and_notes_against_the_real_server`:
    - against the real server (GM off)
    - `/note find the wagons`, then `alt+8` shows `#1 find the wagons`
    - `alt+1` shows the Stats tab with `Might`
    - the status bar shows `Mira L1 · HP 44/44`

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): the tabbed side panel with Alt+1-8, arrows and refresh"`

---

## Settled here

- **Tab order:** the tabs follow §12's order (Stats, Skills, Abilities, Gear, Inventory,
  Journal, Codex, Notes), and Alt+1…8 map to it.
- **Transient views:** panels that aren't tabs (`/look`, `/find`, `/help`, `/recall`,
  `/places`, `/party`, `/sheet`, `/cost`, `/debug`) show in the side panel as a transient
  view. They aren't kept as tabs.
- **Refresh:** the open tab refreshes after each turn and each reconnect. Closed tabs
  refresh when opened.
- **Clearing:** `/clear` clears only the client's view; the stored story is untouched.
