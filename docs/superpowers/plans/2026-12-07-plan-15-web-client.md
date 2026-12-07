# The Web Client Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the terminal client with a browser client, served by the TaleWeaver server, in the "Field journal" look, then delete the terminal client.

**Architecture:** A React + TypeScript single-page app in `web/` talks to the unchanged protocol 1.10 (REST + play WebSocket). The server gains a cookie login for browsers and serves the built app. A pure play reducer ports the terminal client's rules; screens are components that draw server views and send the same intents.

**Tech Stack:** React 19.3.1, Vite 8.4.1, TypeScript 7.0.2, Vitest 5.1.2, Testing Library, Playwright 1.65.2, @fontsource Courier Prime + Crimson Pro; FastAPI on the server.

**Spec:** `docs/superpowers/specs/2026-12-07-web-client-design.md`

## Global Constraints

- Protocol stays 1.10; `OLDEST_CLIENT` unchanged; no new message types.
- The web app lives in `web/` (never under `packages/`: the uv workspace globs `packages/*`).
- Nothing is loaded from another origin; CSP exactly as spec 3.3.
- Cookie `tw_session`: HttpOnly, SameSite=Strict, Path=/api/v1, Max-Age 30 days, Secure over HTTPS; cookie-authenticated requests need header `X-TaleWeaver: web`.
- Palette and type exactly as spec Section 5; Courier Prime for frame, Crimson Pro for story.
- Server architecture rules hold: `fastapi` only in `entrypoints`; new confinement rows go in `tests/confinement.py`; modules under 650 lines.
- Always finish with the full `uv run pytest -q`; `npm ci` must have run in `web/`.

## Review Focus

1. Reconnect while a turn is streaming: the resynced stored blocks must replace the live text once, with no duplicated blocks (Task 6 test `reconnect mid-turn shows each block once`).
2. The same game opened in a second tab: the first tab says "opened somewhere else" and stops, with no reconnect loop (Task 6 test `4001 is final`).
3. A session that expires while the player is on the games page or in play: any 401 or close 4003 lands on the login page (Task 5 test `401 goes to login`, Task 6 test `4003 is final and logs out`).
4. A narrow window (under 1000 px) or a screen taller than the viewport: the side panel is a drawer and screen sheets scroll (Task 11 Playwright check at 900×700).
5. A long story (hundreds of blocks after "Show earlier"): the feed stays responsive; blocks are memoised by seq (Task 7 test `renders 500 blocks`).

---

### Task 1: Browser login with a cookie

**Files:**
- Modify: `packages/server/src/taleweaver_server/entrypoints/api/deps.py`, `auth.py`, `play.py`
- Test: `packages/server/tests/test_api_session.py`

**Interfaces:**
- Produces: `POST /api/v1/auth/session` (LoginRequest → UserInfo + cookie), `POST /api/v1/auth/session/redeem` (RedeemInviteRequest → 201 UserInfo + cookie), `DELETE /api/v1/auth/session` (204, cookie cleared); constants `SESSION_COOKIE = "tw_session"`, `WEB_HEADER = ("x-taleweaver", "web")` in `deps.py`; `request_token(request) -> str` used by `TokenDep`; `ws_token(ws) -> str | None` in `deps.py`.

- [ ] Step 1: tests — `test_session_login_sets_a_strict_http_only_cookie` (Set-Cookie has HttpOnly, SameSite=strict, Path=/api/v1, Max-Age=2592000; no Secure over http; Secure when `x-forwarded-proto: https` is trusted or base_url is https), `test_cookie_needs_the_web_header` (GET /me with cookie and no header → 401; with `X-TaleWeaver: web` → 200), `test_bearer_still_works`, `test_session_logout_deletes_the_token_and_cookie` (then /me → 401), `test_redeem_sets_the_cookie`, `test_ws_with_cookie_and_same_origin_plays`, `test_ws_with_cookie_and_foreign_origin_is_closed_4003`, `test_ws_with_cookie_and_no_origin_is_closed_4003`.
- [ ] Step 2: run, see them fail.
- [ ] Step 3: implement; Origin check compares `urlsplit(origin).netloc` to the `host` header, case-insensitive.
- [ ] Step 4: `uv run pytest -q packages/server/tests/test_api_session.py packages/server/tests/test_api_auth.py packages/server/tests/test_play_ws.py` passes.
- [ ] Step 5: commit `feat(server): browser login with an HttpOnly cookie`.

### Task 2: Serving the web app

**Files:**
- Create: `packages/server/src/taleweaver_server/entrypoints/web.py`
- Modify: `config.py` (`web_dir: str = ""`), `entrypoints/api/app.py` (mount last)
- Test: `packages/server/tests/test_web_serving.py`

**Interfaces:**
- Produces: `mount_web(app: FastAPI, web_dir: str) -> None`; `WEB_PAGES = ("/", "/login", "/new", "/test", "/play/{game_id}")`; `WEB_HEADERS` (spec 3.3).

- [ ] Step 1: tests with a tmp dir holding `index.html` and `assets/app-abc.js`: each page answers the index with `no-cache` and every WEB_HEADERS header; `/assets/app-abc.js` is immutable; `/play/not-a-uuid` 404; `/api/v1/health` and `/admin/login` unaffected; with `web_dir=""` `/` answers 200 text naming `npm run build`.
- [ ] Step 2–4: fail, implement, pass.
- [ ] Step 5: commit `feat(server): serve the web client`.

### Task 3: Protocol types for TypeScript

**Files:**
- Create: `tools/gen_web_protocol.py`, `web/src/protocol/generated.ts` (generated), `tests/test_web_protocol.py`

**Interfaces:**
- Produces: `generate() -> str` and `main()` (`--check` exits 1 when stale). TS names equal the pydantic class names; unions `ServerMessage`, `ClientMessage`, `ScreenView`; `PROTOCOL_VERSION`, `CLOSE_*` consts. Tuples become TS tuples (`[string, string]`).

- [ ] Step 1: tests — `test_generated_file_is_current`; `test_server_fields_are_required_and_client_defaults_optional` (`StoryBlock.speaker: string | null` required; `Command.args?: string[]`); `test_literals_become_string_unions` (`kind: "fight"`).
- [ ] Step 2–4: fail, implement from `model_json_schema(mode=…)` with `$defs`, pass.
- [ ] Step 5: commit `feat: TypeScript protocol types generated from the protocol package`.

### Task 4: The web project, look and gate

**Files:**
- Create: `web/package.json`, `package-lock.json`, `vite.config.ts` (proxy `/api` with ws to :8000), `tsconfig.json`, `index.html`, `src/main.tsx`, `src/App.tsx`, `src/routing.ts`, `src/api/http.ts`, `src/styles/{tokens,base}.css`, `src/ui/*`, `src/test-setup.ts`, `tests/test_web.py`; `.gitignore` gains `web/node_modules`, `web/dist`, `web/test-results`, `.superpowers/`.

**Interfaces:**
- Produces: `Route = {page:"login"} | {page:"games"} | {page:"new"} | {page:"test"} | {page:"play", gameId:string, command?:string}`; `parseRoute(path) -> Route`, `pathOf(route) -> string`, `useRoute() -> [Route, navigate(route, {replace?})]`. `api` object: `login`, `redeem`, `logout`, `me`, `games`, `createGame`, `archiveGame`, `packs`, `archetypes`, `scenarios`, `startScenario`; throws `ApiError {status, code, message}`; on 401 calls the registered `onUnauthorized`. UI: `Bar {value,max,kind:"hp"|"mp"|"xp"}`, `Sigil {name, size}`, `Button`, `Sheet` (modal: focus trap, Esc), `Rows {rows}` (empty value = heading), `KeyHint`.

- [ ] Step 1: Vitest tests: routing round-trips; http adds `X-TaleWeaver: web` and `credentials: "same-origin"`, maps ErrorResponse, calls onUnauthorized on 401 (Review Focus 3); `Bar` clamps.
- [ ] Step 2–4: fail, implement, pass (`npm test`, `npm run typecheck`, `npm run build`).
- [ ] Step 5: `tests/test_web.py` (slow): fails with "run npm ci in web/" when `web/node_modules` is missing, else runs typecheck, test, build.
- [ ] Step 6: commit `feat(web): the web project, its look and the gate`.

### Task 5: Login, games, new game, test mode

**Files:** `web/src/pages/{Login,Games,NewGame,TestMode}.tsx` + tests; `App.tsx` wiring (`me` on load decides login vs games).

- [ ] Step 1: tests — Login posts session, shows the server's message on 401; invite mode posts redeem; Games lists newest first, Archive asks then calls DELETE; Test mode link only for admins; NewGame preselects the default pack, needs a hero name, sends options; TestMode starts a scenario and navigates to play with the command; `401 goes to login`.
- [ ] Step 2–5: fail, implement, pass, commit `feat(web): log in, games, a new game, test mode`.

### Task 6: The play core (no DOM)

**Files:** `web/src/play/{input,connection,state}.ts` + tests.

**Interfaces:**
- `parseInput(text, suggestions) -> {kind:"none"} | {kind:"local", name:"quit"|"clear"} | {kind:"send", message: Action|Command}` (throws `InvalidInput` over 2000 chars).
- `class PlayConnection(url, {afterSeq: () => number, onMessage, onState, backoff=[1,2,5,10], WebSocketImpl})`, `.send(msg) -> boolean`, `.close()`; states `connecting | open | reconnecting | ended(reason)`; `FINAL_CLOSES` map with spec 4 texts.
- `playReducer(state, event) -> state`; events: `{t:"server", m}`, `{t:"opened", reconnect}`, `{t:"action", text}`, `{t:"command", name}`, `{t:"quiet", name}`, `{t:"closeScreen", kind}`, `{t:"showEarlier"}`, `{t:"clear"}`, `{t:"ended", reason}`. State: `blocks`, `hiddenBefore`, `live`, `busy`, `suggestions`, `status`, `catalog`, `members`, `commands`, `tabs`, `cards`, `screen` (current), `queue`, `lootWaiting`, `dropping`, `notes`.
- [ ] Step 1: tests porting the terminal client's play and feed tests: backlog cut to 3 turns with hiddenBefore; seq dedupe; live narration replaced; busy refuses a 2nd action; quiet panels not carded; fight then loot order; nothing over a fight; dropped late form answer; fight ended during reconnect; `reconnect mid-turn shows each block once`; `4001 is final`; `4003 is final and logs out`; backoff 1,2,5,10,10.
- [ ] Step 2–5: fail, implement, pass, commit `feat(web): the play core`.

### Task 7: The play page

**Files:** `web/src/pages/Play.tsx`, `web/src/play/ui/{StatusBar,StoryFeed,Suggestions,CommandInput,SidePanel,Card}.tsx` + css + tests.

- [ ] Step 1: tests — blocks render by kind (dialogue speaker, roll tone class, player prefix); suggestions click sends Action; typing `2` Enter picks suggestion 2; `/` opens completion from the catalog, Tab completes, choices with notes after a space, `on ` lists members; `/help` card adds `/quit` and `/clear`; side panel fetches the tab quietly and refreshes after turn_done; member picker only on member tabs; `renders 500 blocks` under 1 s.
- [ ] Step 2–5: fail, implement, pass, commit `feat(web): the play page`.

### Task 8: Fight and loot

**Files:** `web/src/screens/{Fight,Loot}.tsx` + tests.

- [ ] Step 1: tests — actions grouped by tab; a single-target action sends at once; a multi-target action asks the target (cards clickable, Esc back); sends `{type:"intent",screen:"fight",choice,step}`; pick in flight disables; outcome banner + Continue closes; loot Continue and Gear (`/gear`).
- [ ] Step 2–5: fail, implement, pass, commit `feat(web): fight and loot screens`.

### Task 9: Shop

**Files:** `web/src/screens/Shop.tsx` + test.
- [ ] Step 1: tests — + and − send `look` with the whole basket; sold out can't +; member picker sends `member`; Haggle only when `can_haggle`; Pay disabled with `problem`; detail card shows about/compare.
- [ ] Step 2–5: fail, implement, pass, commit `feat(web): the shop`.

### Task 10: Gear, level-up, camp

**Files:** `web/src/screens/{Gear,LevelUp,Camp}.tsx` + tests.
- [ ] Step 1: tests — gear wear/drink/take_off intents, member switch sends look; level-up + and − stage and send look, Save sends save, disabled with problem; camp Rest sends the rest action, Gear/Level up send commands with the member id.
- [ ] Step 2–5: fail, implement, pass, commit `feat(web): gear, level-up and camp`.

### Task 11: Browser journeys and polish

**Files:** `tests/web_e2e_server.py` (in-memory app, replay GM script, seeded admin `mira`, built `web/dist`), `web/playwright.config.ts`, `web/e2e/*.spec.ts`; `tests/test_web.py` runs Playwright too.
- [ ] Step 1: journeys — log in, new game, opening narration shows, an action plays a scripted turn, a fight scenario to victory and loot, shop scenario buys, gear wears, level-up saves, camp; screenshots to `web/test-results/`; narrow window check (Review Focus 4).
- [ ] Step 2: look at every screenshot; fix layout and style issues found.
- [ ] Step 3: commit `test(web): browser journeys`.

### Task 12: Delete the terminal client

**Files:** delete `packages/client`, `entrypoints/api/client_index.py` and its tests, `tests/{test_client_server,test_client_index_with_uv,test_one_client,client_server_helpers}.py`; modify root `pyproject.toml`, `uv.lock`, `deploy/server.Dockerfile` (node stage), `config.py` (drop `client_wheels_dir`), `tests/confinement.py`, `tests/test_packages.py`, `tests/test_deploy.py`, `tests/test_smoke.py` (httpx + websockets), `README.md`, `docs/deploy.md`, `CLAUDE.md`, `.env.example`.
- [ ] Step 1: delete and rewire; smoke drives the API and checks `/` serves the app.
- [ ] Step 2: `uv run pytest -q` all green (print FAILED lines).
- [ ] Step 3: commit `feat!: the browser is the client; the terminal client is gone`.

### Task 13: Whole-branch review

- [ ] Run a code review of the branch; fix what's real; full gate; update memory.
