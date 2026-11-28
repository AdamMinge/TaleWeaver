# The inline client: TaleWeaver in your terminal

**Status:** approved design, 2026-11-28. It replaces the screens part of Section 12 of
`2026-11-26-taleweaver-design.md` (the Textual client); Section 12's distribution,
platform and credential rules still stand.

## Intent

The owner finds the Textual client plain and wants it to feel like InfinityRoll's: the
story printed straight into the terminal, coloured, with a prompt at the bottom that
suggests commands as you type. InfinityRoll got this with Rich (drawing) and
prompt_toolkit (input and the small screens drawn under the prompt). TaleWeaver's client
is rebuilt the same way. **InfinityRoll is a source of concepts only** (CLAUDE.md): its
look, layout and key scheme are the reference, its code is not copied.

Success: playing feels like a modern CLI tool, not a full-screen app. The story stays in
the terminal's scrollback; typing `/` shows what you can do; every mechanic screen
(fight, shop, gear, level-up, camp, loot) still works, by keys, in place.

## Goals

- **Launcher.** Plain `taleweaver` walks you in, inline, with no full-screen takeover:
  1. no saved server: ask for its URL and check it (today's `ServerCheck`)
  2. no valid token: log in, or redeem an invite (a choice between the two)
  3. your games as an arrow-key list (title, hero, pack, last played) plus **New game**;
     on a game, `a` archives it after a y/N confirmation; `l` logs out
  4. New game asks, in turn: the pack (an arrow-key list, the server's default first and
     marked), the class (with its attributes and skills shown beside the highlighted
     one), the hero's name, a title and a premise (one line each; the title may be left
     empty, as today)
  5. then play. `/quit` returns to the games list; Ctrl+D or `q` on the list exits.
  Subcommands: `taleweaver ping <url>`, `taleweaver login [server]`,
  `taleweaver logout`, `taleweaver --version`. Later, `taleweaver update` (milestone 9).
- **Play.**
  - The story prints into the terminal (Rich), never in a box: each turn opens with a
    dim rule `── Turn 12 ──`; your action in a band (`▸ You  …`); rolls coloured by
    outcome (critical bold green, success green, partial yellow, fail red); named
    speakers, each in a stable colour picked from their name; narration in a soft warm
    colour; notices, leads and errors in their own styles; the GM's suggestions as
    `1) …  2) …`.
  - Narration streams in live while the GM writes it; the turn's stored blocks then
    replace the streamed text (as today: the committed block wins on reconnect too).
  - While a turn is with the GM the prompt shows it's waiting and takes no new action
    (local commands like `/clear` still work).
  - **The prompt** sits at the bottom. Under it, a one-line status: the hero, HP and MP
    (coloured by how low they are), gold, the place and the day, and a dim key hint.
  - **Suggestions dropdown.** Typing `/` lists every command, local and the server's,
    with its one-line help; it narrows as you type. After a command and a space it
    suggests that command's argument values with a short note (party members, items you
    carry, skills, abilities, people present, merchants, as fits the command). On an
    empty line, ↑ recalls history as usual; typing a digit picks the GM's suggestion.
  - **The panel.** Tab on an empty line, Alt+1…8 or F1…F8 open the tabs (Stats, Skills,
    Abilities, Gear, Inventory, Journal, Codex, Notes) under the prompt, at most a third
    of the terminal; Tab/Shift+Tab switch tabs, ↑↓ and PgUp/PgDn scroll, ←→ switch party
    member, Esc closes, sending a line closes it.
- **Mechanic screens** open in place under the prompt (never full screen, never clearing
  the terminal), are driven by keys, are redrawn after every key, and are erased when
  done; what they did is in the story already (see the calls below). Same screens and behaviour as
  today's Textual ones: fight (tabs of actions/abilities/items, digits, Enter, turn
  order, sides with HP bars, the log, Esc refused until the outcome, Enter to continue),
  loot (`g` opens gear), shop (basket, haggle), gear, level-up and camp. They render the
  server's `ScreenState` views and send `ScreenIntent`s with the `step` token, exactly as
  today; screens never open each other, the play loop routes between them.
- **Reconnect** as today: automatic, with backoff, resyncing from the last stored block;
  a screen open during a drop is redrawn from the resent state, and one closed while a
  request was out stays closed.
- **Look.** One theme module holds every style (a One Dark–like palette: gold #e5c07b,
  green #98c379, red #e06c75, blue #61afef, purple #c678dd, dim #808080, rule #585858,
  warm narration #d8cfb8). `NO_COLOR` set, or `--no-color`, keeps layout and markers but
  drops colour. Works on a light terminal (no light-on-light text).

## Non-goals

- No change to game rules, the server's play logic or what the GM does.
- No full-screen mode and no mouse.
- The admin panel's redesign (Tabler) is a separate design, done after this.
- No standalone builds (Section 12 still holds).

## Anti-goals

- Copying InfinityRoll's code.
- Losing any capability today's client has (local commands, server commands, every
  screen, reconnect and resync, the step token, stale-screen handling, the default pack
  first, invite redemption, archiving).
- Keys Windows Terminal intercepts (Alt+Enter, Ctrl+Tab, Ctrl+Shift+…, F11).
- Ever printing the token or a password.

## Constraints

- The client still depends only on the protocol package and its own libraries; never on
  the engine or the server (import-linter contract). Textual is removed; the client
  gains `prompt_toolkit` and `rich` (exact pins at plan time). Confinement rules gain
  rows for them, limited to the client's UI package.
- Windows Terminal and Linux terminals are supported (prompt_toolkit's Windows input is
  required to work); a terminal under 80×24 still works, with the panel and screens
  stacking instead of side by side.
- Async throughout: the WebSocket and the prompt share one asyncio loop. Story output
  printed while the prompt waits appears above it without breaking the line being typed.
- Not a terminal (piped input or output): the launcher and play say they need a terminal
  and exit with code 2; `ping`, `login`, `logout` and `--version` still work.
- Protocol: compatible, additive (1.8): the `CommandCatalog` message and an optional
  `StoryBlock.turn`. Old clients ignore both.

## Approaches considered

- **A. Keep Textual and restyle it** (theme, story styling, a dropdown widget). Cheaper:
  it keeps about 2,400 lines of screens. The owner chose against it: what they want is
  the feel of the story living in the terminal, which a full-screen app can't give.
- **B. Rebuild inline on prompt_toolkit + Rich, as InfinityRoll did. Chosen.**
- Getting in: **a launcher (chosen)** against InfinityRoll-style separate subcommands
  (`login`, `games`, `new`, `play <name>`), which make you type a new command for every
  step.

## The parts the owner decided

- B, the inline client, modelled on InfinityRoll's look and keys.
- The launcher as the way in, with the few subcommands above for scripts.
- The admin panel follows, as its own piece of work, on Tabler.

## Designer's calls (the owner may correct these)

- **Where completion data comes from: the server's command catalogue.** On join, and
  after every turn and screen change, the server sends a `CommandCatalog` message
  (protocol 1.8): each command's name, aliases, usage and help, and for those that take
  an argument the values that fit now, each with a short note (computed from the game:
  party, inventory, skills, abilities, people present, merchants). The client adds its
  local commands. One small message per turn, no round trip per keystroke over the
  internet. The server's existing command registry gains a per-command "what fits"
  hook; commands without one suggest nothing after the space.
- **The status line** is fed by today's `StatusLine` message; no new data.
- **The panel's tabs** are fed by today's panel commands, fetched when a tab opens and
  cached for the turn.
- **Credentials** stay where they are (platformdirs, today's file); the launcher reuses
  them, so an existing install logs straight in.
- **Tests** drive prompt_toolkit with its pipe input and a dummy output, and render
  frames to plain text for asserts, at the same depth as today's Textual tests: every
  screen's keys, the dropdown's contents, the launcher's paths, reconnect.
- **Command replies print into the story.** `/look`, `/help`, `/party`, `/recall`,
  `/codex …`, `/cost` and the rest print into the scrollback as a small titled card (a
  dim rule with the title, then its rows), the way InfinityRoll showed `/look`. Errors
  print as one red line. Only the eight tabs live in the under-prompt panel, which has no
  other "view" mode. `/help` prints one card: local commands, then the server's.
- **Narration streams in a live area just above the prompt** (revised while planning):
  the server streams a turn's narration first and sends all its stored blocks (your
  line, rolls, narration, dialogue, changes) after it, so printing streamed lines
  straight into the scrollback would put the rolls and your own line after the story.
  The live area shows your pending `▸ You …` line and the narration's newest lines (at
  most a third of the terminal); when the stored blocks arrive it clears and they print
  into the scrollback in their order. After a reconnect mid-stream the committed blocks
  print as usual.
- **The turn rule needs the turn number:** protocol 1.8 also adds an optional
  `StoryBlock.turn` (the server already stores it), so `── Turn 12 ──` is drawn wherever
  the turn changes, replayed history included.
- **Opening a game prints only its recent story:** the "Previously:" recap if there is
  one, then the last 3 turns of the backlog (older turns are not reprinted; the server
  sends what it sends today, the client cuts it). Reconnects print only what is new.
- **Digits** work as today: a number, then Enter, sends that suggestion
  (`input.parse_input`); no instant keys, so actions that start with a number still work.
- **No client-written screen summary.** What a screen did reaches the story as the
  server's own `change` blocks, printed above the open screen as they arrive (as the
  story prints above the prompt). The "one-line summary" above means exactly those.
- **Light terminals:** two palettes, `dark` (the default, the colours above) and
  `light` (the same hues, darker), chosen by `--theme light|dark` or a `theme` field in
  the client's config file; body text uses the terminal's own foreground in both.
  `NO_COLOR` / `--no-color` wins over either.
- **`taleweaver login [server]`** runs the server and login/invite steps on their own
  (interactive: it needs a terminal), replacing the saved server when one is given;
  `taleweaver logout` forgets the token (works without a terminal). The games list has
  no "change server" entry: `login <server>` is how you switch.
- **Building it without breaking main:** the new client is built alongside the Textual
  one (its own package inside `taleweaver_client`, reached by `taleweaver --inline`
  while it's being built). Each plan leaves main fully playable. The last plan makes the
  inline client the default and deletes the Textual code and dependency.

## Left to the builder

- Module layout inside `taleweaver_client` (e.g. `launcher/`, `play/`, `screens/`,
  `theme.py`) and how the frames are composed.
- Exact glyphs, spacing and the key hints' wording, within the look above.
- How tests are organised; which of today's pure helpers (parsing input, close reasons,
  the connection) are kept as they are (most should be).
- How the plans split the work (likely: launcher and play first, then the screens, then
  the catalogue's argument suggestions).
