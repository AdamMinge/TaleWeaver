# Framed screens: a prettier inline client

Date: 2026-12-05. Owner's request, this conversation. Builds on the inline client design
(`2026-11-28-inline-client-design.md`); everything there still holds unless changed here.
The approved look is direction **A, Framed** on the prototype page
https://claude.ai/artifact/2gFu8t2iYmH3DZ9XYii1z9 (the source is the `framed` renderers in
that page; it is the visual reference for every screen below).

## 1. Intent

The owner finds the client's screens plain: everything is the same colour, sections run
into each other, and nothing marks what kind of thing a line is. They want "a great CLI
GUI for each game element": prettier, more colour so elements differ from each other,
clearer sections. They compared three directions and chose **Framed**: every section in a
rounded box with its own colour.

## 2. Goals, non-goals, anti-goals

**Goals**
- Every mechanic screen (fight, shop, gear, level-up, camp, loot) drawn as on the
  prototype: coloured rounded boxes per section, a title (and optional right-hand text)
  in the top border, segmented bars for HP / MP / XP, a `❯` on the chosen row, compare
  rows with `▲`/`▼`, key hints with the key in bold.
- The command panels (`/sheet`, `/stats`, `/skills`, `/party`, `/inventory`, `/journal`,
  …) drawn as a framed card.
- The story's markers: `◇` before a roll, `❝` before dialogue, `✚` before a gain (red
  `−` lines for a loss), numbered suggestions as `1`-style keycaps, and the status line
  as `♥ 30/44  ◆ 5/11  ● 12 gold  Mira L3 · Day 3, 19:00 · Wendt`.
- Both themes (dark, light) and `--no-color` look right; boxes and glyphs stay without
  colour.

**Non-goals**
- No change to keys, flows, what the server sends, or the protocol.
- No new information on screens (the prototype's content is today's content, restyled);
  where the prototype shows something the client doesn't receive, it's left out.
- No full-screen mode.

**Anti-goals**
- A screen that no longer fits: nothing may be cut off at 80×24.
- Characters that render double-width in Windows Terminal and break alignment.
- Colour as the only carrier of meaning (it must read without colour).

## 3. Approaches considered

- **A small framing kit of our own — chosen by the owner** ("1"): helpers that return
  the same `list[Text]` lines screens draw today; matches the prototype exactly.
- **Rich `Panel` / `Table`:** less code, but no right-hand text in a top border and hard
  to hold to a row budget. Rejected.
- **A full-screen UI:** rejected long ago (the inline client).

## 4. Decisions made by the owner

- Direction A, Framed (prototype page).
- The framing kit (approach 1).
- Scope: every screen, the command panels, the story markers and the status line.
- Short terminals fall back to a compact layout (accepted with the proposal).

## 5. The design

### 5.1 The kit (`taleweaver_client/term/frame.py`)

Pure functions over Rich `Text` (no I/O), all given an explicit width:

- `box(title, lines, width, colour, *, right=None) -> list[Text]`: `╭─ TITLE ───── right ─╮`,
  `│ line │` (padded/cut to width), `╰──╯`. The border and the title take the box's
  colour; `title` and `right` may be `Text` with their own styles.
- `side_by_side(left, right, left_width, gap=2) -> list[Text]`.
- `bar(value, maximum, width, style) -> Text`: `▰` filled, `▱` empty (empty in the rule
  colour).
- `hp_style(value, maximum, theme) -> str`: green above half, gold above a quarter, red.
- `keys(pairs, theme) -> Text`: `↑↓ choose · ⏎ act …` with the key bold.
- `compact(title, colour) -> Text`: the fallback section header, `━ TITLE`, for short
  terminals.
- Glyphs, one place (`GLYPHS`): `❯ ▶ ★ ✝ ♥ ◆ ● ✓ ◇ ❝ ✚ ⏎ ⇥ ▰ ▱` and box drawing. A test
  checks each is one cell wide (prompt_toolkit's `get_cwidth`). `⚔` and `⛨` are emoji-
  capable and render double-width in some terminals, so they are **not** used (designer's
  call): titles carry words (FIGHT, Defence). The owner's real-terminal run confirms the
  rest in Windows Terminal (`taleweaver sandbox` opens every screen).

### 5.2 Colours

New theme styles (both palettes), named by role, so screens never hold hex values:
`frame_fight` (red), `frame_party` (green), `frame_foes` (red), `frame_move` (gold),
`frame_shop` (gold), `frame_wares` (cyan), `frame_bag` (purple), `frame_card` (blue),
`frame_gear` (cyan), `frame_worn` (green), `frame_level` (purple), `frame_attrs` (gold),
`frame_skills` (cyan), `frame_camp` (orange), `frame_loot` (green), `frame_panel` (gold);
plus `status_effect` (purple), `weakness` (orange), `better` (green), `worse` (red),
`chosen` (bold gold, the `❯`), `key` (bold). The palettes gain `cyan` and `orange`
fields (dark `#56b6c2` / `#d19a66`; light `#0184bc` / `#c18401` — the same values the
speaker colours already use). Card titles (FOR MIRA, IF WORN) are blue; the rows inside
keep the body colour.

### 5.3 Screens

Each screen keeps its class, keys and `body(room, columns)` contract. The base chrome
changes (designer's call): the `── title` rule goes (each screen's header box carries the
title), and `hint()` returns `Text` so keys can be bold; a notice (an error or `done`
sentence) is a line above the hints — red for errors, green for `done`. Content follows
the prototype, **limited to what the client receives** (designer's calls, from the
builder check):

- Not shown, because the server doesn't send it: a fight member's level, loot XP and who
  shared it, "✓ known" abilities in level-up (only learnable ones arrive), the per-stat
  caps behind level-up bars.
- **Compare rows** arrive as strings (`"4 → 6"`), so the client draws them as given, with
  the value after `→` in the `change` colour — **no ▲/▼ and no green/red** (the client
  can't know whether higher is better for every stat without the server saying so; a
  later protocol field could add it).
- **Level-up values** are numbers with a green `+n` when planned — no bars (the caps live
  in the engine).
- Kept, placed: the fight's taunt (a gold italic line under the log), its outcome banner
  (replaces the move box: `VICTORY`/`DEFEAT`/`FLED` box in green/red/gold with the
  server's text), the "ended while you were away" state, "(nothing here)"; the shop's
  problem/done/notes and the `m compare` key; gear's done; level-up's preview (in the
  header box), problem and done; each loot item's rows (dim, under the item); camp's
  usable list (a line in the camp box); the fight rating exactly as the server sends it
  (`fair (60% win)`).

Per screen:

- **Fight:** a header box (`⚔ FIGHT  <foes>`, right: `fair · 60% win`) holding the turn
  order; PARTY and FOES boxes side by side (members with `▶` for the one acting, level,
  `♥` bar and numbers, `◆` MP bar, statuses in purple; foes with `★` for a boss, `✝ down`,
  statuses and `weak:` in orange); the log lines (`·` then text); a "Mira's move" box
  with the tabs in its top border (`[Actions] Abilities Items`) and the choices
  (`❯ 1 Attack Pack Leader      slash 6–9`).
- **Shop:** a header box (SHOP, merchant, attitude; right: `h haggle`) with the haggle
  state and purse; WARES and YOUR BAG boxes side by side (price in gold with `●`, `×n`
  dim, `won't buy` italic dim); the FOR <member> card box (compare rows with `→` and
  `▲`/`▼`); the basket line.
- **Gear:** a header box (GEAR, member; right: `[ ] member`) with the member's stats;
  WORN and BAG boxes side by side (actions coloured: drink green, wear blue, other dim
  italic); the IF WORN / IF TAKEN OFF card box.
- **Level-up:** a header box (LEVEL UP, member · level) with an XP bar and the points
  left as coloured `●` counts; ATTRIBUTES and SKILLS boxes side by side with value bars
  (`■` current blue, `■` planned green, `·` room), `+n` in green; an ABILITIES box
  (`✓ known` green, learnable dim).
- **Camp:** a CAMP box with each member's `♥`/`◆`/XP bars and `● n points` when points
  wait; the cursor stays on the members and the keys stay as today (`g` gear, `l` level
  up, `r` rest act on the highlighted member) — the prototype's WHAT NOW cursor is **not**
  used (no key or flow changes); the keys show as keycaps in the hints. Coins and time
  come from the latest status line the client already has.
- **Loot:** a VICTORY box: `+` items, gold, XP.
- **Card panels** (`card()` in `story.py`, every command's reply): a box in `frame_panel`
  titled with the panel's title; headings inside become a bold coloured line; values
  matching `HP a/b`, `MP a/b` or `<n> <currency>` get the HP / MP / gold styles. The
  prototype's bespoke `sheet` is a style reference only (Panel rows can't carry its
  layout). The tab panel under the prompt is **not** boxed (it has few rows to spare); it
  gets the same value colours and a coloured tab bar.

### 5.4 Story and status line

- Rolls: `◇` then the text in the roll's tone colour. Dialogue: `❝ Speaker  text` in the
  speaker's colour. Changes: `✚` (blue) or, for a text starting with `-`/`−`, red.
- Suggestions: one per line, each `n` as a keycap (`key` style) then the text in blue.
- The turn rule: `╶─ turn 12 ───…╴` in the rule colour.
- Status line: `♥ 30/44` (HP style), `◆ 5/11` (blue), `● 12 gold` (gold), then
  `Mira L3 · Day 3, 19:00 · Wendt` dim; any extra (`Thinking…`, `TEST`) after.

### 5.5 Height and width

- Screens are drawn for the terminal's real width, at least 80 columns assumed for side by
  side (today's `WIDE = 76` threshold stays: narrower, the two boxes stack).
- **Fitting, in order** (designer's call; per screen, decided every frame so a resize
  switches):
  1. **Framed** if every box fits with its lists at their minimum (choices 3 rows, bag and
     wares 3, log 1, each party/foe member 1 row).
  2. Else **compact**: each box becomes `compact(title)` plus its lines (no borders), two
     rows saved per box; the same minimums.
  3. Within either, rows are given up in this order until it fits: log lines (down to 1),
     the second line of each member and foe (MP bar, statuses), then the lists are
     windowed down to their minimum (`window()` keeps the cursor in view).
  4. At the minimums the body is cut to `room` as today (only below ~16 rows).
  Snapshot tests pin each screen at 80×24 (framed) and 80×16 (compact).

## 6. Constraints

- Client only; no server, protocol or engine change.
- The layer and size rules stand (650-line limit: split a screen module before it grows
  past it).
- Every existing screen test keeps its meaning; tests that match exact old text are
  updated to the new drawing, with a plain-text snapshot per screen at 80×24 (and the
  compact form at 80×16).
- Finish with the full `uv run pytest -q`.

## 7. Left to the builder

- Exact column widths and padding inside each box, as long as every line fits its box and
  each screen matches the prototype's structure.
- How the compact fallback is wired (a flag on the screen, or a `compact` argument to
  `body`).
- Wording of box titles in capitals (the prototype's).
