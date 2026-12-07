# The web client: TaleWeaver in the browser

Status: approved by delegation (2026-12-07). The owner asked for a GUI in place of the
terminal client, picked the look, then handed every other decision to the designer and asked
for spec, plan and implementation without further questions. Decisions marked *designer's
call* are the designer's, not the owner's.

## 1. Intent

TaleWeaver's terminal client (`taleweaver`, prompt_toolkit + Rich) is replaced by a
**browser client served by the TaleWeaver server itself**. It does everything the terminal
client does (log in, games, a new game, play with the story and side tabs, fights, loot,
shops and haggling, gear, level-up, camp, test mode), and it should look great while doing it.
The terminal client is then deleted: one client, never two.

Why: the owner wants a graphical game, not a terminal one.

### Goals

- Parity with every player-facing feature of the terminal client (Section 6).
- One strong visual identity, "Field journal" (Section 5), the same for every game system.
- Nothing to install: a player opens the server's address in a browser.
- The server stays the only authority. The browser draws what the server computed and sends
  the same intents the terminal client sent.

### Non-goals

- No change to the game rules, the GM, or the wire protocol's messages (the web client
  speaks protocol 1.10 exactly as the terminal client did).
- No per-system skins (Warhammer, D&D, Cthulhu themes). Rejected by the owner in favour of
  one look. Design tokens (CSS variables) keep a later reskin cheap, but none is built.
- No images yet. Generated portraits and item art are a separate, later project; the GUI
  leaves framed portrait slots (monogram sigils for now) where they will go.
- No new gameplay features that need new server data (maps and the like).
- No offline mode, no mobile-first design (it works on a narrow window, but is designed for
  a laptop or desktop screen).

### Anti-goals

- A client that can do something the server didn't allow, or that computes game numbers.
- Two clients living side by side on main.
- A security regression: tokens readable by page scripts, cross-site requests acting for a
  logged-in player, or third-party requests from the page (fonts, CDNs, analytics).

## 2. Approaches considered

1. **Browser app served by the server (chosen).** React + Vite + TypeScript, like the sibling
   project LoreForge. Nothing to install; updates ship with the server; the existing admin
   panel already proves the server can serve hardened static pages.
2. **Desktop app (Tauri or Electron).** A real window and OS integration, but an installer per
   platform, its own update channel and a much bigger toolchain, for no gameplay gain.
3. **Python GUI toolkit (Qt / Textual web).** Keeps one language, but looks dated next to a
   web UI and still needs installing (Qt) or keeps terminal idioms (Textual).

The owner pointed at LoreForge ("like for sibling project LoreForge"), which settles 1.

## 3. Shape of the change

```
web/                         the browser client (npm project; NOT under packages/, which is the
                             uv workspace glob)
  src/protocol/generated.ts  TypeScript types generated from taleweaver_protocol
  src/...                    the app
packages/server/...          serves web/dist at /, adds a cookie login for browsers
packages/client/             DELETED (the terminal client)
tools/gen_web_protocol.py    writes src/protocol/generated.ts
```

### 3.1 Stack (designer's call)

The versions LoreForge already pins: React 19.3.1, react-dom 19.3.1, Vite 8.4.1,
TypeScript 7.0.2, Vitest 5.1.2, Testing Library (react 16.3.3, user-event 14.6.14,
jest-dom 8.0.0), jsdom 29.1.1, @playwright/test 1.65.2 (its Chromium is cached on the dev
machine). Fonts self-hosted from @fontsource (both SIL OFL): **Courier Prime** (typewriter)
and **Crimson Pro** (story serif). No router library, no state library, no CSS framework:
a tiny path router, `useReducer` stores, hand-written CSS on design tokens. Few
dependencies, nothing loaded from another origin.

### 3.2 Protocol types

`tools/gen_web_protocol.py` turns the protocol's pydantic models into TypeScript:
server-to-client and REST response models from their *serialization* JSON schema (every
field present), client-to-server and request models from their *validation* schema (fields
with defaults optional), plus `PROTOCOL_VERSION` and the close codes. A workspace test
regenerates the file and fails when the committed copy differs, so a protocol change can't
silently leave the browser behind.

### 3.3 Serving

- New setting `TALEWEAVER_WEB_DIR` (default `""`). When it names a directory holding
  `index.html`, the server serves the app; otherwise `/` answers a short plain page saying
  the web client isn't built and how to build it.
- `/assets/*`: Vite's hashed files, `Cache-Control: public, max-age=31536000, immutable`.
- The app's pages, `/`, `/login`, `/new`, `/test`, `/play/{game_id}`, all answer `index.html`
  with `Cache-Control: no-cache` (the router reads the path).
- Headers on every web page: `Content-Security-Policy: default-src 'self'; img-src 'self'
  data:; connect-src 'self'; style-src 'self'; font-src 'self'; frame-ancestors 'none';
  base-uri 'none'; form-action 'self'`, `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`.
- Docker: a `node:22` build stage runs `npm ci && npm run build` in `web/`; the image copies
  `dist` to `/web` and sets `TALEWEAVER_WEB_DIR=/web`. The client wheels stage, the
  `/client` pages and `TALEWEAVER_CLIENT_WHEELS_DIR` go away.
- Development: `npm run dev` in `web/` serves the app with hot reload and proxies `/api`
  (WebSocket included) to `localhost:8000`.

### 3.4 Logging in from a browser (designer's call)

A browser can't put an `Authorization` header on a WebSocket, and a token in page storage is
readable by any script that ever runs there. So browsers use a cookie:

- `POST /api/v1/auth/session` (`LoginRequest`) and `POST /api/v1/auth/session/redeem`
  (`RedeemInviteRequest`) log in exactly as `/auth/login` and `/auth/redeem-invite` do (same
  throttle, same opaque token), answer `UserInfo`, and set the token in cookie
  `tw_session`: `HttpOnly`, `SameSite=Strict`, `Path=/api/v1`, `Max-Age` 30 days, `Secure`
  when the request came over HTTPS. The server's idle rule (`TOKEN_IDLE`) still applies.
- `DELETE /api/v1/auth/session` deletes the token and clears the cookie.
- Every REST endpoint takes the token from `Authorization: Bearer …` (as today: tools, tests,
  future clients) **or** from the cookie. A cookie-authenticated request must also carry
  the header `X-TaleWeaver: web`, which a cross-site form can't send and a cross-site
  `fetch` can't send without a CORS preflight the server never grants. Without it: 401
  `unauthorized`. (SameSite=Strict already keeps the cookie off cross-site requests; this is
  the second lock.)
- The play WebSocket takes the token from the header or the cookie. With the cookie, the
  `Origin` header must be present and name the same host and port as the `Host` header
  (cross-site WebSocket hijacking); otherwise close 4003.

The bearer endpoints stay: the cookie is an addition, not a replacement.

## 4. Client architecture

```
src/
  main.tsx, App.tsx          mounts; the router picks a page
  routing.ts                 path <-> page; pushState navigation
  api/http.ts                REST: fetch, same-origin cookie, X-TaleWeaver header,
                             ErrorResponse -> ApiError(status, code, message)
  protocol/generated.ts      generated (3.2)
  protocol/index.ts          parse a server frame (by `type`), version helpers
  play/connection.ts         one WebSocket per game: Hello{after_seq}, reconnect with backoff
                             (1, 2, 5, 10 s, then every 10 s), final close codes
  play/state.ts              the play store: a pure reducer over server messages and
                             player events (story feed, live narration, busy, suggestions,
                             status, catalog, tabs, screen routing)
  play/input.ts              a typed line -> action, command, client command or nothing
  pages/                     Login, Games, NewGame, TestMode, Play
  play/ui/                   story feed, status bar, side panel, input with suggestions
  screens/                   Fight, Loot, Shop, Gear, LevelUp, Camp
  ui/                        shared bits: Bar, Sigil, Button, Modal, KeyHint, Rows
  styles/                    tokens.css, base.css, one css file per area
```

The play reducer ports the terminal client's rules (they were hard-won and are tested):

- **Story feed.** Stored blocks are kept once, in `seq` order; `last_seq` goes into the
  reconnect Hello. On the first connection the backlog is held until the first non-story
  message, then the last 3 turns are shown and a "Show N earlier turns" control reveals the
  rest (the terminal could only say they were cut). Unstored blocks (seq null) show at once.
  `narration_chunk` text streams into a live block that the turn's stored blocks replace;
  the narration's `[[suggestions]]` tail never shows (the server already filters it).
- **Busy.** An action marks the game busy ("The game master is thinking…") until
  `turn_done` or an error; a second action while busy is refused locally. Commands are never
  blocked.
- **Quiet commands.** The client asks `/help` on connect (for the command list), `/party`
  (for member names) and the open tab's command, without printing their panels; a panel the
  player asked for shows as a card in the feed. Tabs are refreshed after every `turn_done`
  and after every screen change.
- **Screens.** Fight screens open first and stay until the player dismisses the ended fight;
  loot that arrives during a fight waits for it. Nothing opens over a fight. Shop, gear and
  level-up update in place when open; one closed while a request was out drops the late
  answer. After a reconnect, a fight screen the server didn't resend before the first status
  line has ended meanwhile. Camp's buttons act through play: rest sends the action "We make
  camp and rest.", gear and level-up send `/gear <member>` and `/levelup <member>`.
- **Input.** `/name args` is a command (`/quit` leaves; `/clear` clears the feed), a bare
  number picks a shown suggestion, anything else is an action (max 2000 characters).
- **Final closes.** 4001 "opened somewhere else", 4003 back to the login page, 4004 "this game
  no longer exists", 4009 "reload the page to get the new version", 4000 "the server didn't
  understand the client": no retry. Others reconnect.
- **Test mode.** A scenario's command is sent once, at the first status line of the first
  connection. The status bar shows TEST; leaving returns to the scenario list.

## 5. The look: "Field journal" (picked by the owner)

One look for every game, chosen from mockups (`.superpowers/brainstorm/…/one-look.html`,
option B): an explorer's journal read by lamplight.

- **Palette** (tokens): background `#13110d`, raised panels `#1b1812`, ink `#ddd3bf`, muted
  `#8a7e66`, lamplight amber accent `#d1a24a`, edges `#3a3326`; HP `#a4493a`, MP `#4d7391`;
  tones good `#8fae6b`, mixed `#d1a24a`, bad `#c0584a`.
- **Type.** Courier Prime for the frame: status, labels, buttons, rolls, numbers, commands.
  Crimson Pro for the story, at a comfortable reading size (about 19 px, 1.6 line height,
  about 68 characters a line).
- **Story blocks.** Narration: serif paragraphs. Dialogue: the speaker in small caps, the
  line behind a thin amber rule. Roll: typewriter, ◇ marker, coloured by tone. Change: ✚ for
  gains, losses in red. Player: typewriter, muted, `›` prefix. System: muted italic. A
  new block fades in; streaming narration shows a blinking caret.
- **Frame.** A top status bar (hero, level, HP and MP bars, coins, day and hour, place,
  connection state), the story column in the middle, a right-hand side panel (party with
  sigils and bars, then the tabs Stats, Skills, Abilities, Gear, Inventory, Journal, Codex,
  Notes), the input at the bottom with suggestion chips above it. Under 1000 px the side
  panel becomes a drawer.
- **Screens** open as large framed sheets over the dimmed story, each with a title in
  spaced typewriter capitals, boxed sections, and a key-hint footer. Subtle paper grain
  (CSS only), thin double rules, no rounded "app" look.
- **Motion** is small and optional: fades, bar transitions; `prefers-reduced-motion` turns
  them off.
- **Accessibility.** Semantic HTML, every control reachable by keyboard, visible focus,
  `aria-live="polite"` on the story, dialogs that trap and restore focus, contrast of at
  least 4.5:1 for text.

## 6. Pages and screens (parity checklist)

- **Login.** Username and password; "I have an invite" switches to code, username,
  password. Errors from the server shown as written.
- **Games.** The player's games (title, hero and level, pack, last played) newest first;
  Continue, Archive (with a confirmation). "New game". "Test mode" for admins. Log out.
- **New game.** Pack (the server's default first, with descriptions), class (archetype
  cards with attributes, skills and abilities), hero name (required), title (optional),
  premise (optional), options: narration language (2–30 characters), suggestions on/off,
  rolls few/normal/many, permadeath. Create, then play.
- **Test mode** (admins). The scenarios (title, summary, what it opens); starting one plays
  its fresh test game; leaving comes back here.
- **Play.** Section 4 and 5: story, live narration, suggestions (click, or type the
  number), input with slash-command completion from the server's `CommandCatalog` (names,
  usage, help, argument choices with notes, `on <member>`), `/help` card listing the
  server's commands plus `/quit` and `/clear`, cards for every other panel reply,
  notices, errors, side panel with member picker for Stats, Skills, Abilities and Gear,
  reconnect banner.
- **Fight.** Party and foes as cards (sigil, name, HP and MP bars, statuses, learned
  weaknesses, boss mark, the actor highlighted, fallen greyed), the turn order, the danger
  rating, the boss's taunt, the log. Moves are two-step: pick an action (grouped Actions,
  Abilities, Items, with detail), then click a target card or a target in the list when
  the action has several; Esc steps back. Picks send the choice index with the view's
  step; a pick in flight disables the others. The outcome (victory, defeat, fled) shows a
  banner; Continue closes the screen, then loot opens if there was any.
- **Loot.** Items with counts and what they do, coins; Continue, or Gear (opens
  `/gear`).
- **Shop.** Merchant, attitude, today's haggle line; wares and the party's bag with
  basket controls (+, −), sold-out and won't-buy notes; a detail card (about, compare for
  the chosen member); member picker; net total against coins, the problem line; Haggle (when
  allowed) and Pay; the last trade line. Every change sends the whole basket (`look`).
- **Gear.** Member picker; worn slots (take off) and the bag (wear, drink) with detail and
  compare; stats, HP, MP; the last change's line.
- **Level-up.** Member picker; level, XP, points left; attributes, skills and abilities
  with + and − staging (`can_add`, notes); the preview; the problem line; Save.
- **Camp.** Members (level, HP, MP, XP, points to spend, down), when and where, usable
  items; Rest, Gear and Level up per member.

## 7. Removing the terminal client

Delete `packages/client` and everything that exists only for it: the `taleweaver`
workspace member and source, the `/client` install page and package index
(`entrypoints/api/client_index.py`), the wheels build stage, `TALEWEAVER_CLIENT_WHEELS_DIR`,
the client tests and helpers in `tests/` (`test_client_server.py`,
`test_client_index_with_uv.py`, `test_one_client.py`, `client_server_helpers.py`), the
client's confinement rows. The smoke test (`tests/test_smoke.py`) keeps its job — the real
stack, a replayed GM, a game played to the end of a turn — but drives the server through
its HTTP and WebSocket API with `httpx` and `websockets` (dev dependencies), and checks that
`/` serves the web app. README, `docs/deploy.md` and `CLAUDE.md` describe the browser
client. Protocol version and `OLDEST_CLIENT` are unchanged.

## 8. Testing

- **Vitest** (jsdom): the play reducer (feed, backlog cut, live narration, busy, quiet
  commands, screen routing incl. fight→loot and dropped late answers, reconnect rules),
  input parsing, the connection's reconnect and final closes (fake WebSocket), the REST
  client, and component tests for every page and screen (render a view, click, check the
  intent sent).
- **Playwright** (Chromium): journeys through the real server and the built app — log in,
  create a game, play a scripted GM turn, fight to the end, loot, shop, gear, level up, test
  mode — and full-page screenshots for review. The server runs in-process with in-memory
  storage and the `replay` model, as the workspace's client tests did.
- **Python**: cookie login, logout and the `X-TaleWeaver` rule; WebSocket cookie auth and the
  Origin check; serving (pages, assets, headers, the not-built page); the generated
  protocol file is current.
- **The gate**: `uv run pytest -q` runs the web checks too (`tests/test_web.py`: typecheck,
  Vitest, build, Playwright; marked `slow`, and needing `npm ci` in `web/` first, which the
  test says when it's missing).

## 9. Left to the builder

Exact component breakdown, CSS details, keyboard shortcuts beyond those listed, wording of
small UI texts, how the scripted e2e server is started, and the order of work.
