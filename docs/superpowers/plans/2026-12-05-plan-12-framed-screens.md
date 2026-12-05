# Plan 12: framed screens — a prettier inline client

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** every mechanic screen, command card, story marker and the status line drawn in
the approved "Framed" look: coloured rounded boxes per section, segmented bars, bold keys —
fitting 80×24, with a compact form for short terminals.

**Architecture:** a pure framing kit (`term/frame.py`) builds `rich.text.Text` lines; a
layout helper fits a screen's blocks into its rows (framed, else compact, trimming in a
fixed order); each screen's `body()` describes its blocks instead of drawing lines by hand.
Client only.

**Tech Stack:** Rich `Text`, prompt_toolkit (`get_cwidth`), the existing screen base.

**Spec:** `docs/superpowers/specs/2026-12-05-framed-screens-design.md` (the authority);
the visual reference is the `framed` renderers in the prototype page
https://claude.ai/artifact/2gFu8t2iYmH3DZ9XYii1z9 (source on disk at
`/tmp/claude-1000/-home-adam-Documents-projects-TaleWeaver/cdf921d4-7037-45b0-9603-7a3a32e956ed/scratchpad/tw-screens/index.html`).

## Global Constraints

- Client only: no server, protocol or engine change; no key or flow change.
- Glyphs: only those in `frame.GLYPHS` plus box drawing; every one is one cell wide
  (`prompt_toolkit.utils.get_cwidth(ch) == 1`). No `⚔`, no `⛨`.
- Colours only through theme style names; both palettes gain `cyan`, `orange` and the
  `frame_*` / role styles of spec §5.2. `--no-color` keeps boxes, glyphs and layout.
- Compare rows are drawn as the server sends them, the value after `→` in `change`;
  no ▲/▼, no green/red judgement.
- Not drawn (not received): fight member levels, loot XP, "known" abilities, level-up bars.
- Every line ≤ the terminal width; a screen's drawing ≤ its rows (nothing cut at 80×24).
- Module size ≤ 650 lines (split a screen module if needed).
- Finish every task with the full `uv run pytest -q`, printing the FAILED lines.

## Review Focus

1. **Width:** at 80 columns and at the narrow threshold (`WIDE = 76`, boxes stack below
   it) no line overflows, in framed and compact form, with long names (24-character items,
   a 4-member party, 6 foes).
2. **Height:** at 80×24, 80×20 and 80×16 the cursor row is always visible and nothing
   below the hints is lost (the status line stays in the last row).
3. **No colour:** with `--no-color` every screen still reads (boxes, glyphs, `❯`, `+n`).
4. **Light theme:** every new style exists in both palettes (a test over the style names).
5. **Behaviour unchanged:** every existing key test still passes unchanged in meaning
   (only drawn-text assertions move to the new look).

---

### Task 1: The framing kit and the colours

**Files:** create `term/frame.py`; modify `term/theme.py`; test `tests/test_term_frame.py`

**Interfaces (produced):**
```python
GLYPHS: Final[str]  # "❯▶★✝♥◆●✓◇❝✚⏎⇥▰▱"
def box(title: Text | str, lines: Sequence[Text], width: int, style: str, *, right: Text | None = None) -> list[Text]
def compact(title: Text | str, style: str, width: int, *, right: Text | None = None) -> Text   # "━ TITLE ━━━━ right"
def side_by_side(left: Sequence[Text], right: Sequence[Text], left_width: int, gap: int = 2) -> list[Text]
def bar(value: int, maximum: int, width: int, style: str, empty_style: str) -> Text           # ▰…▱…
def ratio(text: str) -> tuple[int, int] | None   # "30/44" -> (30, 44); anything else -> None
def keys(pairs: Sequence[tuple[str, str]], theme: Theme) -> Text   # bold key, dim words, " · "
```
`Theme` gains palette fields `cyan`, `orange` and styles: `frame_fight frame_party
frame_foes frame_move frame_shop frame_wares frame_bag frame_card frame_gear frame_worn
frame_level frame_attrs frame_skills frame_camp frame_loot frame_panel status_effect
weakness chosen key keycap`, plus `hp_style(value, maximum) -> str` (moved from screens).

- [ ] **Step 1: failing tests:**
  - `test_box_draws_rounded_borders_with_title_and_right_text`: `box("PARTY", [Text("Mira")], 20, "green")`
    plain lines are `["╭─ PARTY ─────────╮"` … exact, `"│ Mira             │"`,
    `"╰──────────────────╯"]`; with `right=Text("fair")` the top ends `─ fair ─╮`; every
    line is exactly 20 cells; a too-long line is cut, never widening the box.
  - `test_compact_header_is_one_line`: `compact("FOES", "red", 30).plain == "━ FOES " + "━" * 23`.
  - `test_side_by_side_pads_the_left_block` (left lines padded to `left_width`, uneven heights).
  - `test_bar_and_ratio`: `bar(30, 44, 10, …).plain == "▰▰▰▰▰▰▰▱▱▱"`; `bar(0, 0, 4, …)` is all empty;
    `ratio("30/44") == (30, 44)`; `ratio("—") is None`.
  - `test_every_glyph_is_one_cell_wide` (each of `GLYPHS` and `╭╮╰╯│─━`).
  - `test_every_new_style_exists_in_both_palettes` and `test_no_color_has_no_styles_but_keeps_glyphs`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): the framing kit and its colours`

### Task 2: Screen chrome and fitting

**Files:** `term/screens/base.py`, `term/frame.py` (`Block`, `fit`); tests
`tests/test_term_frame.py`, `tests/test_term_screens.py`

**Interfaces (produced):**
```python
@dataclass(frozen=True)
class Block:
    title: Text | str
    style: str                      # a frame_* style
    lines: Sequence[Text]
    right: Text | None = None
    cursor: int | None = None       # a line to keep in view when the block is windowed
    minimum: int = 1                # lines it may shrink to
    optional: frozenset[int] = frozenset()   # lines dropped first (a member's 2nd line)
    rank: int = 0                   # lower ranks give up rows first (the log: -1)

Row = Block | tuple[Block, Block] | Text          # a block, two side by side, or a free line
def fit(rows: Sequence[Row], room: int, width: int, theme: Theme) -> list[Text]
```
`fit` follows spec §5.5: framed if it fits once optional lines are dropped and blocks are
windowed to their minimum (lowest `rank` first); else compact (each block `compact(...)`
plus its lines); pairs stack when `width < WIDE`; the result never exceeds `room` rows or
`width` cells. `InlineScreen.render` drops the `── title` rule; `hint()` returns `Text`
(built with `frame.keys`); a notice is drawn above the hints in `error` (red) style, or
`good` (green) when the screen marks it `done`.

- [ ] **Step 1: failing tests:**
  - `test_fit_frames_when_there_is_room` / `test_fit_goes_compact_when_short`
    (three blocks of 4 lines: room 20 → borders; room 12 → `━` headers, no `╭`).
  - `test_fit_drops_optional_lines_and_shrinks_the_lowest_rank_first` (a log block rank -1
    shrinks to 1 before a choices block loses a row).
  - `test_fit_keeps_the_cursor_in_view` (a 10-line block with cursor 8 windowed to 3 shows line 8).
  - `test_pairs_stack_below_the_wide_threshold`.
  - `test_screens_have_no_title_rule_and_bold_keys` (a `FakeScreen` subclass in
    `test_term_screens.py`: no `── ` first line; the hint's key spans are bold).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** Existing screens keep working
  (their `hint()` strings wrap into `Text` until each task redraws them).
- [ ] **Step 4: gate** → PASS. **Step 5: commit** `feat(client): screens fit framed or compact`

### Task 3: The fight screen

**Files:** `term/screens/fight.py`; test `tests/test_term_fight.py`

Blocks (spec §5.3): header `FIGHT  <foe names>` (`frame_fight`, right: the rating as
sent) holding the turn order (`▶` current in `chosen`, rest dim, ` › ` rule); PARTY
(`frame_party`) and FOES (`frame_foes`) as a pair — each combatant line `▶`/`★` + name +
`♥` + `bar` + `hp/max` in `hp_style`; second (optional) line `◆` MP bar + statuses
(`status_effect`) and `weak: …` (`weakness`) from `known`; down foes `✝ down` dim; the log
(rank -1, `·` lines) and the taunt (gold italic); the move block titled `<actor>'s move`
with the tabs in its title (`[Actions] Abilities Items`) and choices
(`❯ 1  label        detail`); when over, an outcome block (VICTORY green / DEFEAT red /
FLED gold) instead of the move block.

- [ ] **Step 1: failing tests** (drawn plain text via the existing `term()` helper at the
  given size): `test_fight_draws_framed_sections_at_80x24` (lines start `╭─ FIGHT`,
  `╭─ PARTY` and `╭─ FOES` on one line, `╭─ Mira's move`, a `❯` on the chosen choice,
  `★ Wolf A`, `♥`, `▰`), `test_fight_goes_compact_at_80x16` (no `╭`, `━ PARTY`, the chosen
  choice visible), `test_a_big_fight_fits` (4 members, 6 foes, 30 log lines, 9 choices at
  80×24: ≤ 24 rows, the cursor visible, no line over 80), `test_the_outcome_replaces_the_move`.
  Update existing drawn-text assertions to the new look; key tests unchanged.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): the framed fight screen`

### Task 4: Shop, gear and the item card

**Files:** `term/screens/shop.py`, `term/screens/gear.py`, `term/screens/card.py`; tests
`test_term_shop.py`, `test_term_gear.py`

Shop: header `SHOP  <merchant>  <attitude>` (`frame_shop`, right `h haggle` when it can)
with the haggle line and `● <coins> <currency>`; WARES (`frame_wares`) and YOUR BAG
(`frame_bag`) pair — `❯` on the cursor row, price + ` ●` in gold, `×n` dim, notes dim
italic, basket counts `+n` green; the card block `FOR <member>` (`frame_card`) from
`item_card`: name bold, about rows dim labels, compare rows with the after-value in
`change`; the basket line (`+` buys green, `−` sells red, total in gold); problem as the
notice (red), done green. Gear: header `GEAR  <member>` (`frame_gear`, right `[ ] member`)
with `hp`/`mp`/stats; WORN (`frame_worn`) and BAG (`frame_bag`) pair — actions coloured
(drink green, wear blue, note dim italic); card `IF WORN` / `IF TAKEN OFF`.

- [ ] **Step 1: failing tests:** `test_shop_draws_framed_sections` (`╭─ SHOP`, `╭─ WARES`
  and `╭─ YOUR BAG` on one line, `❯` on the cursor row, `●`, `╭─ FOR Mira`),
  `test_shop_goes_compact_at_80x16`, `test_a_long_bag_scrolls_with_the_cursor`,
  `test_gear_draws_framed_sections`, `test_gear_goes_compact_at_80x16`. Update drawn-text
  assertions.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): framed shop and gear screens`

### Task 5: Level-up, camp and loot

**Files:** `term/screens/levelup.py`, `camp.py`, `loot.py`; tests `test_term_levelup.py`,
`test_term_screens.py`

Level-up: header `LEVEL UP  <member> · Level n` (`frame_level`) with `XP` bar (from
`ratio(view.xp)`; text only when it doesn't parse), points left as coloured `●` counts
(attribute gold, skill cyan, ability purple), the preview rows; ATTRIBUTES (`frame_attrs`)
and SKILLS (`frame_skills`) pair — `❯` cursor, value, `+n` green when staged, note dim;
ABILITIES block (learnable rows, cost note dim, `+` when chosen). Camp: CAMP block
(`frame_camp`, right: `when`) with each member's `♥`/`◆` bars (from `ratio`), XP text,
`● n points` (gold) when points wait, `✝ down` dim; the `usable` line; keys as keycaps in
the hints; cursor on the members (unchanged). Loot: VICTORY block (`frame_loot`): `+ name ×n`
bold, its rows dim beneath, `+ <coins> <currency>` gold.

- [ ] **Step 1: failing tests:** `test_levelup_draws_framed_sections`,
  `test_levelup_goes_compact_at_80x16`, `test_camp_draws_bars_and_points`,
  `test_camp_keys_are_unchanged` (existing key tests stay green), `test_loot_draws_a_victory_box`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): framed level-up, camp and loot`

### Task 6: Story markers, suggestions, cards and the status line

**Files:** `term/story.py` (`render_block`, `turn_rule`, `suggestions_line` → one line per
suggestion, `card`), `term/prompt.py` (`status_text`), `term/panel.py` (tab bar colours,
value colours); tests `test_term_story.py`, `test_term_prompt.py`, `test_term_play.py`

Rolls `◇ ` + tone colour; dialogue `❝ Speaker  text` (speaker colour); changes `✚ ` blue,
or red when the text starts with `-`/`−`; the turn rule `╶─ turn n ───…╴`; suggestions
one per line, `n` as a keycap (`keycap`) then the text in blue; `card()` a box in
`frame_panel` with headings as bold coloured lines and values coloured by pattern
(`HP a/b` → `hp_style`, `MP a/b` → blue, `<n> <currency>` → gold); status line
`♥ 30/44  ◆ 5/11  ● 12 gold  Mira L3 · Day 3, 19:00 · Wendt` (+ extra); the tab panel's
tab bar in `chosen` for the current tab, values coloured as in cards.

- [ ] **Step 1: failing tests:** `test_story_markers` (roll `◇`, dialogue `❝`, gain `✚`,
  loss in red), `test_turn_rule_and_one_suggestion_per_line`, `test_cards_are_framed_with_coloured_values`,
  `test_status_line_glyphs` (and `TEST` still appended), `test_no_color_keeps_the_markers`.
  Update drawn-text assertions (e.g. `"/quit  "` checks, card titles).
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): story markers, framed cards and the status line`

## Settled here

- **Coins at camp** come from the status line already drawn in the screen's last row; the
  camp box doesn't repeat them (spec §5.3's "from the latest status line" is that row).
- **Bars from strings:** `ratio()` parses `a/b` for display only; anything else is shown
  as text.
- **No snapshot files:** tests assert structure (borders, glyphs, sizes, the cursor) so
  small spacing changes don't break them; the owner's real-terminal run in
  `taleweaver sandbox` is the visual check.
