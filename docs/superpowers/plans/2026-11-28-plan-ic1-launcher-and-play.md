# Inline client 1: the launcher and play — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `taleweaver --inline` logs you in, lists your games and plays one in your
terminal: the story printed into the scrollback in InfinityRoll's style, narration
streaming live above a prompt that suggests commands, a status line and the tab panel
under it.

**Architecture:** a new package `taleweaver_client.term` beside the Textual `ui` package
(which stays the default until plan IC3). prompt_toolkit owns input and the small inline
apps (lists, the prompt, the panel); Rich draws the story, printed above the prompt
through `patch_stdout`. Everything below the network is reused: `ClientServices`, the
API client, `PlayConnection`, `parse_input`, the credential store. Mechanic screens come
in plan IC2; until then a screen opening in the inline client prints one line pointing to
the classic client.

**Tech Stack:** Python 3.12, prompt_toolkit 3 (new), Rich 15 (already present), asyncio,
pydantic, the protocol package.

**Spec:** `docs/superpowers/specs/2026-11-28-inline-client-design.md` (the authority for
this work), with `2026-11-26-taleweaver-design.md` Section 12 for distribution and
credentials.

## Global Constraints

- InfinityRoll is a source of concepts only: never copy its code (CLAUDE.md). Do not read
  its `config.yml` files.
- The client never imports the engine or the server (import-linter). New confinement
  rows: `"prompt_toolkit": ["taleweaver_client.term"]`; `rich` stays unrestricted inside
  the client (it is already used by `ui`).
- Protocol 1.8, additive only: `StoryBlock.turn: int | None = None`. Old clients ignore
  it; `OLDEST_CLIENT` stays `(1, 6)`.
- Never print the token or a password. Passwords are typed with echo off.
- Not a terminal (stdin or stdout not a TTY): `taleweaver --inline` prints
  `taleweaver needs a terminal to play; try it in Windows Terminal or any terminal app.`
  to stderr and exits 2.
- Palette (dark): gold `#e5c07b`, green `#98c379`, red `#e06c75`, blue `#61afef`, purple
  `#c678dd`, dim `#808080`, rule `#585858`, narration `#d8cfb8`, band `on grey23`.
  Light: gold `#986801`, green `#50a14f`, red `#e45649`, blue `#4078f2`, purple
  `#a626a4`, dim `#696c77`, rule `#a0a1a7`, narration: the terminal's foreground, band
  `on #e5e5e6`. `NO_COLOR` (non-empty) or `--no-color` drops every colour and keeps
  markers and layout.
- Keys never used: Alt+Enter, Ctrl+Tab, Ctrl+Shift+anything, F11 (Windows Terminal).
- Copy that already exists stays word for word (`THINKING`, `NOT_CONNECTED`, the close
  reasons, `ServerCheck` messages, API error messages).
- Finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Output while typing.** Story lines, notices and errors arriving while the player is
   halfway through a line appear above the prompt and leave the typed text and cursor
   intact.
2. **The live area is bounded.** A long narration streams in an area of at most a third
   of the terminal (its newest lines); it never pushes the prompt off screen, and it is
   gone once the stored blocks print.
3. **Resync never duplicates or drops.** After a reconnect only blocks after the last
   printed seq print; a backlog cut on open still advances the last seq to the newest
   block, so a reconnect doesn't reprint what was cut.
4. **A terminal smaller than 80×24** and a resize mid-turn keep the prompt usable (the
   live area and the panel shrink; nothing raises).
5. **Ctrl+C and Ctrl+D** never leave the terminal in a broken state: Ctrl+C clears the
   line, Ctrl+D on an empty line is `/quit`; leaving play closes the connection.

---

### Task 1: The theme, the story's look and the turn number

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py` (`StoryBlock.turn`),
  `version.py` (`"1.8"`, history comment), `packages/protocol/tests/test_version.py`
- Modify: `packages/server/src/taleweaver_server/application/views.py`
  (`story_block` passes `turn=block.turn`)
- Create: `packages/client/src/taleweaver_client/term/__init__.py`, `term/theme.py`,
  `term/story.py`
- Create: `packages/client/src/taleweaver_client/tabs.py` (moved from `ui/side_panel.py`:
  `TABS`, `LABELS`, `TAB_COMMANDS`, `render_rows`); `ui/side_panel.py` and `ui/play.py`
  import them from there (no behaviour change)
- Test: `packages/client/tests/test_term_story.py`, a server test in
  `packages/server/tests/test_views.py` (or where `story_block` is tested)

**Interfaces:**
- Produces:
  - `theme.Theme` (frozen): `palette: Palette`, `color: bool`; `theme.style(name: str) ->
    str` returns `""` when `color` is off. Names: `player`, `band`, `narration`,
    `system`, `notice`, `change`, `error`, `warning`, `rule`, `dim`, `heading`,
    `roll_good`, `roll_mixed`, `roll_bad`, `hp_ok`, `hp_low`, `hp_bad`, `mp`, `gold`,
    `suggestion`.
  - `theme.choose_theme(name: str | None, no_color: bool, environ: Mapping[str, str]) ->
    Theme` (`None` → dark; `NO_COLOR` non-empty or `no_color` → `color=False`).
  - `story.render_block(block: StoryBlock, theme: Theme) -> Text`
  - `story.turn_rule(turn: int, width: int, theme: Theme) -> Text`: `── Turn 12 ──…` to
    the width
  - `story.suggestions_line(suggestions: Sequence[str], theme: Theme) -> Text`:
    `  1) …   2) …`
  - `story.card(panel: Panel, theme: Theme, width: int) -> RenderableType`: a rule with
    the title, then the rows (headings bold, labels padded, as `tabs.render_rows`)
  - `story.StoryPrinter(theme, width_of: Callable[[], int])`, `.feed(block) ->
    list[RenderableType]`: the turn rule first whenever `block.turn` differs from the last
    block's (blocks with no turn never draw a rule)
  - `story.speaker_style(name: str, theme: Theme) -> str`: crc32 of the name over the
    palette's speaker colours (gold, green, blue, purple, red, and their bright
    variants), stable across sessions

- [ ] **Step 1: Write the failing tests:**
  - `test_story_block_carries_its_turn` (server): `story_block(stored)` has
    `turn == stored.turn`; `test_protocol_version` expects `"1.8"`.
  - `test_term_story.py`:
    - `test_player_line_is_banded`: `render_block(player "I ask Haske")` plain text
      starts `▸ You  I ask Haske` and its style includes the band.
    - `test_rolls_are_coloured_by_tone` (good → green, mixed → gold, bad → red, plain
      `🎲 ` prefix kept)
    - `test_dialogue_uses_a_stable_speaker_colour` (same name, same style across two
      calls; two names differ for a fixed pair)
    - `test_narration_is_warm_in_dark_and_plain_in_light`
    - `test_no_color_keeps_markers_but_no_styles` (every span's style is empty; `▸ You`
      and `🎲` still there)
    - `test_printer_draws_a_rule_when_the_turn_changes` (turns 3, 3, 4 → rule, block,
      block, rule, block; `turn=None` blocks never add one)
    - `test_card_pads_labels_and_bolds_headings`
    - `test_choose_theme_honours_no_color_env`

- [ ] **Step 2: Run them** → FAIL (no `term` package; protocol says 1.7).

- [ ] **Step 3: Implement.** The story's look:
  - player: `▸ You  ` then the text, whole line in `band` + `player` (bold bright)
  - narration: `narration`; dialogue: `Name: ` in the speaker's style, then the text
  - roll: `🎲 ` + text in the tone's style; change: `◆ ` + text in `change` (blue);
    system: `system` (dim italic); a system block starting `Previously: ` in `heading`
    + italic.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit** `feat(client): the inline client's theme and story look; protocol 1.8 StoryBlock.turn`

---

### Task 2: The launcher: server, login, your games and a new game

**Files:**
- Modify: `packages/client/pyproject.toml` (add `prompt_toolkit>=3.0.51`; `uv lock`),
  `tests/confinement.py` (the row above)
- Create: `term/io.py`, `term/widgets.py`, `term/launcher.py`, `term/app.py`
- Modify: `packages/client/src/taleweaver_client/cli.py`: `--inline`, `--theme
  {dark,light}`, `--no-color`
- Test: `packages/client/tests/test_term_widgets.py`, `test_term_launcher.py`,
  `test_cli.py`

**Interfaces:**
- Produces:
  - `io.TermIO` (frozen): `input: prompt_toolkit Input | None`, `output: Output | None`
    (None: the real terminal), and `out: Out` where `Out` is a protocol with
    `print(renderable: RenderableType) -> None` and `width() -> int`. `RichOut(console)`
    is the real one; tests use a Rich `Console(file=StringIO(), width=80)`.
  - `widgets.choose(io, title: str, options: Sequence[Text | str], *, keys: Mapping[str,
    str] = {}, start: int = 0, hint: str = "") -> tuple[str, int] | None` (async): an
    inline list (never full screen, erased when done) with ↑↓, PgUp/PgDn, Home/End, the
    cursor kept in view in a window of at most `max(5, rows // 3)` rows. Enter →
    `("enter", i)`; a key in `keys` → `(key, i)`; Esc, `q` or Ctrl+C → None. `keys` maps a
    key to its hint label (`{"a": "archive"}`), shown in the hint line.
  - `widgets.ask_line(io, label: str, *, secret: bool = False, default: str = "") -> str |
    None` (async; Ctrl+C / Ctrl+D → None)
  - `widgets.confirm(io, question: str) -> bool` (async; `y` → True, anything else False)
  - `launcher.Launcher(services: ClientServices, io: TermIO, theme: Theme, play:
    PlayRunner)`, `async run() -> None`. `PlayRunner = Callable[[GameSummary],
    Awaitable[None]]` (Task 3 provides the real one; tests pass a recorder).
  - `app.run_inline(theme: Theme) -> int`: the terminal check (exit 2 with the sentence
    above), then `asyncio.run(Launcher(...).run())` under `patch_stdout(raw=True)`;
    returns 0.

- [ ] **Step 1: Write the failing tests** (prompt_toolkit `create_pipe_input()` and
  `DummyOutput()`; keys sent as escape sequences):
  - `test_term_widgets.py`:
    - `test_choose_moves_and_picks` (↓ ↓ Enter → `("enter", 2)`)
    - `test_choose_extra_keys_and_escape` (`a` → `("a", i)`; Esc → None)
    - `test_choose_keeps_the_cursor_in_view` (30 options, End → the last is drawn)
    - `test_ask_line_secret_never_echoes` (the typed password is not in the output)
  - `test_term_launcher.py` (with `client_fakes.FakeServer` and `fake_services`):
    - `test_first_run_asks_the_server_then_logs_in` (no credentials → URL, `check_server`
      called, Log in chosen, username/password → credentials saved, games listed)
    - `test_redeem_invite_creates_the_account`
    - `test_wrong_password_says_why_and_asks_again`
    - `test_saved_token_goes_straight_to_the_games`
    - `test_expired_token_asks_to_log_in_again` (`me()` 401)
    - `test_enter_on_a_game_plays_it_then_returns_to_the_list` (the recorder got the
      game; the list is shown again; `q` ends `run()`)
    - `test_archive_needs_confirmation` (`a` then `n` keeps it; `a` then `y` archives)
    - `test_logout_forgets_the_token` (`l` → token cleared, login asked)
    - `test_new_game_lists_the_default_pack_first_and_starts_it` (two packs, the default
      second on the wire: first in the list and marked `default`; class, name, title,
      premise → `create_game` called with them; then the recorder plays the new game)
    - `test_unreachable_server_shows_why`
  - `test_cli.py`: `test_inline_needs_a_terminal` (stdin not a TTY → exit 2, the
    sentence on stderr); `test_inline_flags_choose_the_theme`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** The launcher's lines:
  - Banner once at start: `TaleWeaver` in bold gold, then the version dim.
  - Games list rows: `Title — Hero · Pack · last played <when>` (the date as today's
    games screen shows it); the last row `+ New game`. Hint: `Enter play · a archive ·
    l log out · q quit`.
  - New game: pack list (`(default)` in green after the default's name, the default
    first, stable otherwise); class list with each class's attributes and skills shown
    on the highlighted row's second line; then `Hero's name`, `Title (optional)`,
    `Premise (optional)` lines. Esc at any step goes back one step; at the pack step,
    back to the list.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit** `feat(client): the inline launcher (taleweaver --inline)`

---

### Task 3: Play: the story, live narration, the prompt and its suggestions

**Files:**
- Create: `packages/client/src/taleweaver_client/backoff.py` (moved from `ui/play.py`:
  `DEFAULT_BACKOFF`, `schedule()`; `ui/play.py` imports it)
- Create: `term/prompt.py`, `term/play.py`
- Modify: `term/app.py` (the launcher's `PlayRunner` is a `PlaySession`)
- Test: `packages/client/tests/test_term_play.py`, `test_term_prompt.py`

**Interfaces:**
- Consumes: Task 1's `StoryPrinter`, `card`, `suggestions_line`, `Theme`; Task 2's
  `TermIO`, `PlayRunner`.
- Produces:
  - `prompt.PlayPrompt(io, theme)`:
    - `async ask() -> str | None` (one line; None on Ctrl+D on an empty line)
    - `set_status(status: StatusLine | None, extra: str = "")`; the bottom toolbar is the
      status (as `ui/status.render_status` lays it out, coloured: HP by `hp_ok` /
      `hp_low` / `hp_bad` at > ½, > ¼, ≤ ¼; MP blue; gold coins) then a dim hint `/ commands
      · Tab panel`
    - `live_start(action: str)`, `live_feed(text: str)`, `live_clear()`: the live area,
      drawn above `❯ ` as part of the prompt's message: the pending `▸ You  …` line, then
      the streamed narration's newest lines, at most `max(3, rows // 3)` rows in total
    - `set_commands(rows: Sequence[tuple[str, str]])`: `(usage, help)` rows; the
      completer offers every `/name` (and alias) whose name starts with what's typed,
      with the help as its meta; local commands are always included
    - `invalidate()`
  - `play.PlaySession(services, io, theme, *, prompt_factory=PlayPrompt, backoff=
    DEFAULT_BACKOFF, sleep=asyncio.sleep)`, `async run(game: GameSummary) -> None`

- [ ] **Step 1: Write the failing tests** (`FakeConnection` and `scripted_factory` from
  `client_fakes`; the prompt driven through pipe input; the story read from the Rich
  console's file):
  - `test_term_prompt.py`:
    - `test_slash_lists_commands_with_their_help` (`set_commands` with `/sheet [who]`;
      typing `/` completes to `/sheet` with meta `level, XP and every stat`, and `/quit`
      from the local list)
    - `test_completions_narrow_as_you_type` (`/sh` → only `/sheet`)
    - `test_live_area_is_capped_to_a_third` (rows 24, 50 streamed lines → 8 rows drawn,
      the newest)
    - `test_status_line_colours_low_hp`
  - `test_term_play.py`:
    - `test_a_turn_prints_its_blocks_in_order_under_a_rule` (send `I ask`, chunks then
      stored blocks player/roll/narration/dialogue then TurnDone with two suggestions →
      the story has `── Turn 1 ──`, `▸ You  I ask`, `🎲 …`, the narration, `Haske: …`, `1)
      … 2) …` in that order; no streamed text printed twice)
    - `test_narration_streams_in_the_live_area_then_clears`
    - `test_a_digit_sends_that_suggestion`
    - `test_an_action_while_the_gm_is_busy_is_refused` (`Wait for the game master to
      finish.`; a `/command` still goes)
    - `test_command_replies_print_as_cards` (`/look` → Panel → a card in the story);
      `test_help_merges_local_commands`
    - `test_opening_prints_the_recap_and_the_last_three_turns` (backlog turns 1–6 plus a
      `Previously:` block → turns 4–6 and the recap; a dim `… 3 earlier turns` line; the
      last seq is the newest block's)
    - `test_reconnect_prints_only_new_blocks` (lost connection → `Reconnecting…`, then
      `Reconnected.`; `after_seq` sent is the newest; replayed blocks ≤ last seq skipped)
    - `test_refused_connection_ends_with_the_reason` (401 → the reason, then Enter returns)
    - `test_quit_and_ctrl_d_leave_and_close_the_connection`
    - `test_a_screen_points_to_the_classic_client` (a `ScreenState` → one yellow line:
      `This screen isn't in the inline client yet: play it with plain taleweaver.`; printed
      once per screen kind per session)
    - `test_output_while_typing_keeps_the_line` (a block arrives mid-typing; the typed
      text is still in the buffer and is sent intact on Enter)

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Play's rules (the spec's calls, as amended in its "Live
  narration" correction):
  - On a fresh open (`after_seq == 0`) stored blocks are held until the first message
    that isn't a `StoryBlock`; then the blocks of the last 3 distinct turns print (a
    `Previously:` block among them prints too), preceded by `… N earlier turns` (dim)
    when some were cut. On a reconnect everything after the last seq prints.
  - Sending an action: `live_start(text)`, busy until `TurnDone` or `ErrorMessage`.
    `NarrationChunk` → `live_feed`. Stored blocks of the turn → `live_clear()` (once),
    then print through the `StoryPrinter`. `TurnDone` → the suggestions line.
  - On join, a quiet `Command("help")` fills `set_commands` from the reply's rows (its
    card is not printed); `/help` typed by the player prints the card with local rows
    appended.
  - Local commands: `/quit` (`/q`, `/exit`) leaves; `/clear` clears the terminal screen
    (the story is kept on the server).
  - Ended (a refused connection): the reason in bold red, then `Press Enter to return to
    your games.` and one `ask()`.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit** `feat(client): inline play — story, live narration, the prompt and command suggestions`

---

### Task 4: The tab panel under the prompt

**Files:**
- Create: `term/panel.py`
- Modify: `term/prompt.py` (the toolbar shows the panel above the status when open; key
  bindings), `term/play.py` (fetching tabs quietly, refreshing after a turn)
- Test: `packages/client/tests/test_term_panel.py`

**Interfaces:**
- Consumes: `tabs.TABS`, `tabs.LABELS`, `tabs.TAB_COMMANDS`, `tabs.render_rows`.
- Produces: `panel.TabPanel`: `open: bool`, `tab: str`, `member: str` (`""`: the hero),
  `scroll: int`, `members: list[str]`; `keep(panel: Panel) -> bool` (stores a tab's
  reply; True when it is the one shown); `fragments(rows: int, columns: int,
  theme) -> list[tuple[str, str]]` (the tab bar with the current tab reversed, the
  member's name when not the hero, then the rows window, at most `max(5, rows // 3)`
  lines); `step_tab(delta)`, `step_member(delta)`, `scroll_by(n)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_tab_on_an_empty_line_opens_the_panel_and_fetches_the_tab` (Tab → panel open on
    Stats, a quiet `Command("stats")` sent; its reply drawn under the prompt, not printed
    into the story)
  - `test_tab_and_shift_tab_switch_tabs_and_fetch` (Gear asks `/worn`)
  - `test_alt_and_function_keys_open_a_tab` (Alt+3 and F3 → Abilities)
  - `test_left_right_switch_member` (party rows `Mira L2`, `Odo L1` → `Command("stats",
    ["Odo"])`; the tab bar shows `Odo`)
  - `test_up_down_and_page_keys_scroll_the_panel` (only while the line is empty)
  - `test_escape_and_sending_a_line_close_it`
  - `test_the_open_tab_refreshes_after_a_turn` (quietly)
  - `test_the_panel_shrinks_on_a_small_terminal` (rows 16 → at most 5 lines)

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.** Members come from a quiet `/party` fetched when the panel
  first opens: each row's label minus its trailing ` L<level>` (plan IC3 replaces this
  with the command catalogue's member list). Tab on a non-empty line still completes
  (prompt_toolkit's default); Tab opens the panel only on an empty line.

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit** `feat(client): the inline tab panel`

---

## Settled here

- **The inline client is opt-in (`--inline`) until IC3.** Main stays fully playable:
  plain `taleweaver` is still the Textual client, including every mechanic screen.
- **Live narration (amends the spec's call).** The server streams a turn's narration
  first and sends all its stored blocks (the player's line, rolls, narration, dialogue,
  changes) after it. Printing finished lines straight into the scrollback would put the
  rolls and the player's own line after the narration. So the narration streams in a
  live area just above the prompt, and when the stored blocks arrive the area clears and
  they print in their order. The spec's "Designer's calls" is updated to say so.
- **Shared pure pieces move out of `ui`** (`tabs.py`, `backoff.py`) so `term` never
  imports Textual code, and IC3 can delete `ui` whole.
- **Theme from the config file** (the spec's `theme` field) comes in IC3 with
  `taleweaver login`/`logout`; IC1 has the flags.
