# Plan 7c: Shops and Haggling — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The party can trade with merchants.
- The game master gives a person wares with an `open_shop` operation: content ids and
  counts. The engine prices them.
- The player types `/shop [merchant]`. A shop screen opens showing:
  - the merchant's wares beside the party's bag
  - a basket for buying and selling
  - a comparison card ("before → after") against what a chosen party member wears
  - one haggle per merchant per day: a Persuade roll by the party's best talker, its
    difficulty set by the merchant's attitude
  - one payment for the whole basket, sales first, all or nothing
- Trades and haggles leave lines in the story.

**Architecture:** This is the third of milestone 7's four plans (7a fights on the server,
7b the fight and loot screens, **7c shops**, 7d gear, level-up and camp).
- **Stock** is a field on the merchant's entity (`Entity.shop`, migration 0009).
  `open_shop` sets it, and Resolve validates it.
- **`application/trade.py`** builds the `ShopView`. It holds the merchant, the basket and
  the chosen member, and computes every price, count, total and comparison. It also
  plays the haggle and the payment.
- **The basket lives in the client**, as input state, like text being typed. Every
  change sends a `ShopIntent` with the whole basket. The server answers with a fresh
  view, and its echo of the basket is the truth: it is clamped to stock and to what the
  bag holds.
- **The client's `ShopScreen`** draws the view and turns keys into intents. The play
  screen routes it as it routes the fight screen.

**Tech Stack:** pydantic 2, SQLAlchemy Core and Alembic (migration 0009),
`taleweaver_engine.economy` (`price_of`, `buy_price`, `sell_price`, `haggle`),
`taleweaver_engine.equipment` (`can_equip`, `preview`), Textual 8, and protocol 1.5.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §7: prices from `price_of`, merchants paying half, one Persuade haggle per merchant
  per day with the difficulty set by attitude, stock chosen by the model and priced by
  the engine
- §8.1: the `OpenShop` operation
- §9: the shops feature list
- §10: per-merchant daily haggle state in `game_state`
- §11: thin client, with basket totals and "before → after" previews computed by the
  server
- §12: modal screens routed by the play screen

## Global Constraints

- **Strict amounts:**
  - Prices come only from `price_of`, `buy_price` and `sell_price`.
  - The model never names a price, a markup or a discount.
  - Only the haggle moves prices: −20% (critical), −10% (success), 0 (partial),
    +10% (fail), for that merchant, for that game day.
- **The haggle:**
  - The skill is `persuade`. The talker is `best_haggler` among living party members.
  - The difficulty comes from the merchant's attitude (`TIER_BY_ATTITUDE`), defaulting
    to neutral.
  - It rolls the game's dice and saves them.
  - It is stored as `state.haggles[merchant_id] = {"day": d, "pct": p}`.
  - A second haggle the same day is refused with
    `"You've already haggled with {name} today."`.
  - A pack with no `persuade` skill: `"No one here can haggle."`.
- **The payment is all or nothing, in one unit of work:**
  - Sales go first, so their coin can pay for the buys. Sold items join the merchant's
    stock.
  - Any refusal leaves coin, bag and stock untouched.
- **Free action:** trading takes no turn and no model call.
- **Not during a fight, and not in an ended game:**
  - `/shop` and shop intents during a fight are refused with `"Not during a fight."`.
  - In an ended game: `"This story has ended."`.
- **Merchants here:** people at the party's location who are active, not secret, and
  whose `shop` is set. An empty stock still counts, since the merchant still buys.
- **The client:**
  - Imports only the protocol, Textual and Rich.
  - Keys: `↑`/`↓`, `←`/`→`/`Tab`, `Enter`/`+`, `-`, `h`, `m`, `p`, `Escape`.
    All are free in Windows Terminal.
- **Protocol 1.5** is additive. The server's `OLDEST_CLIENT` becomes `(1, 5)`: clients
  and server are released together, and a 1.4 client would ignore `/shop`'s screen.
- **Copy** (exact strings):
  - the help line: `"↑↓ choose · ←→ wares/bag · Enter add · - remove · h haggle · m compare · p pay · Esc leave"`
  - leaving with a basket: `"Leave without paying? Esc again to leave."`
  - the trade line: `"{buyer} buys {list} from {merchant} and sells {list}, paying {n} {currency}."`
    and its buy-only, sell-only, `"receiving {n}"` and `"paying nothing"` forms
  - the haggle line: `"{merchant}'s prices −10% today."`, `"+10%"`, or `"unchanged today"`
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Payment races and stale baskets.** The stock or the purse changes between a view
   and a payment, through another tab's command or an aftermath that adds coin. The
   payment re-validates under the game lock, refuses with a clear sentence, and changes
   nothing.
2. **Selling what is worn, or more than is held.** The bag column lists only carried
   items, never equipped ones. A forged intent selling more than is held, or an item not
   in the bag, is clamped in the view and refused on payment.
3. **The haggle across days and merchants.**
   - The next game day allows a new haggle.
   - Each merchant's haggle is separate.
   - A dropped (secret or gone) merchant can't be traded with, even with an old screen
     open.
4. **Sold-out stock and zero prices.**
   - A count of 0 shows "sold out" and can't be added.
   - An item the merchant won't pay for (`sell_price` 0) shows "won't buy" and can't be
     added to sells.
   - An `open_shop` naming an item with no price is dropped by Resolve.
5. **The screen across a reconnect and a fight.**
   - The shop screen survives a reconnect with its basket.
   - A fight started meanwhile (it can't be, since trading takes no turn) or an ended
     game refuses intents with an error on the screen, and the connection stays usable.

---

### Task 1: Merchants and their stock

**Files:**
- Modify: `packages/server/src/taleweaver_server/domain/world.py`:
  `Entity.shop: dict[str, int] | None = None` (item id → count left, at least 0).
- Create: `adapters/db/migrations/versions/0009_shops.py`, adding the `entities.shop`
  JSONB column (nullable). Its downgrade drops the column, warning in its docstring that
  stock is lost.
- Modify: `adapters/db/tables.py` and `adapters/db/repositories.py` (entities round-trip
  `shop`), and `tests/fakes.py`
- Modify: `domain/plan.py`:
  - `class StockLine(_Strict)`: `item: str`, `count: int`
  - `class OpenShop(_Op)`: `op: Literal["open_shop"]`, `merchant: str`,
    `stock: list[StockLine]`, `reason: str`
  - `OpenShop` joins `Operation`.
- Modify: `application/brain/resolve.py`, `prompts.py` (`RULES`), `context.py` (a
  merchant's line in the world context ends `" · trades: Potion ×3, Sword ×1"`, or
  `" · trades"` when empty)
- Test: `test_resolve.py`, `test_plan.py`, `test_repository_contract.py`,
  `test_context.py`, `pack_builders.py` (adds `persuade`, presence)

**Interfaces:**
- **The resolver:**
  - The merchant must be a known person, not gone.
  - There can be at most 12 lines, each with a count of 1 to 20 and a known item whose
    `price_of` is above 0. The same item may not appear twice.
  - It replaces the entity's `shop` with `{item: count}`. An empty list keeps the shop
    open with nothing for sale, and the merchant still buys.
  - Its change line is `"{Name} will trade — /shop"` (none when the merchant is secret).
    The summary lists the wares with their prices.
- **`RULES`** gains: "To let the party trade, use `open_shop` on a person who is here,
  with item ids (look them up) and counts. The engine sets every price; only the party's
  haggle moves them. An empty stock still lets the party sell."

- [ ] **Step 1: Write the failing tests.**
  - `test_open_shop_sets_stock_and_says_so`
  - `test_open_shop_refusals`:
    - an unknown merchant
    - a place instead of a person
    - a gone person
    - an unknown item
    - an item with price 0
    - a count of 0 or 21
    - 13 lines
    - a duplicate item

    Each is dropped with its reason, and the entity is unchanged.
  - `test_a_secret_merchant_gets_no_line`
  - `test_entity_shop_round_trips` (contract, memory and SQL)
  - The context line, and the plan-limits test still within 16 union parameters.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(trade): merchants and their stock, set by the GM"`

---

### Task 2: Protocol 1.5 and the trade service

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py`, `version.py`,
  `__init__.py`
- Create: `packages/server/src/taleweaver_server/application/trade.py`
- Modify:
  - `application/commands.py` (`/shop` in the default commands)
  - `entrypoints/api/play.py` (routes `ShopIntent`, `OLDEST_CLIENT = (1, 5)`)
  - `entrypoints/wiring.py` (`Services.trade`)
- Test: `packages/protocol/tests/test_messages.py`, `test_version.py`,
  `packages/server/tests/test_trade.py` (new), `test_play_ws.py`

**Interfaces (protocol 1.5):**
- `class ShopIntent(WireModel)`:
  - `type: Literal["shop"] = "shop"`
  - `merchant: str` (the entity id)
  - `action: Literal["look", "haggle", "pay"]`
  - `buys: dict[str, int] = {}` and `sells: dict[str, int] = {}`
  - `member: str = ""` (`""` means the hero)

  It joins `ClientMessage`.
- `class ShopLine(WireModel)`:
  - `item: str`, `name: str`
  - `price: int`: each, buying for wares and the merchant's offer for the bag
  - `count: int`: what's left after the basket (stock for wares, held for the bag)
  - `basket: int`
  - `note: str = ""`: `"sold out"`, `"won't buy"`, or `can_equip`'s reason for the chosen
    member
  - `about: list[tuple[str, str]]` (`item_rows`)
  - `compare: list[tuple[str, str]] = []`: for wearable items, the chosen member's
    `preview` rows `(label, "before → after")`
- `class ShopView(WireModel)`:
  - `kind: Literal["shop"] = "shop"`
  - `merchant: str`, `merchant_name: str`, `attitude: str`
  - `haggle: str`: `""` when there was none today, else the haggle line
  - `can_haggle: bool`
  - `member: str`, `members: list[tuple[str, str]]` (id, name; living members)
  - `wares: list[ShopLine]`, `bag: list[ShopLine]`
  - `buys: dict[str, int]`, `sells: dict[str, int]`: the clamped echo
  - `total: int`: net, positive to pay
  - `coins: int`, `currency: str`
  - `problem: str`: `""` when payable, for example `"Not enough gold: 46 needed, 20 held."`
    or `"The basket is empty."`
  - `done: str`: the last trade or haggle line
- `ScreenState.screen` gains `"shop"`, and `view` gains `ShopView` (tag `"shop"`).
- **`application/trade.py`:**
  - `merchants_here(world) -> list[Entity]`
  - `find_merchant(world, wanted: str) -> Entity`. It raises `TradeError` with
    `"No merchant here."`, `"Which merchant? Oda, Bram"`, or
    `"No one called {echo} trades here."`.
  - `shop_view(world, merchant, buys, sells, member_id, *, done="") -> ShopView`, which
    is pure and clamps the basket.
  - `class TradeError(DomainError)`
  - `class TradeService(uow_factory, clock)`:
    - `async open(game_id, owner_id, wanted: str) -> ScreenState`
    - `async act(game_id, owner_id, intent: ShopIntent) -> TradeStep`, where
      `TradeStep(screen: ScreenState, blocks: list[StoredBlock])`
    - Haggle and pay run under `lock_game` in one unit of work and append their story
      lines at the current turn number. Haggle stores a roll block and a change line;
      pay stores one change line.
- **`/shop [merchant]`** is a command whose reply is the `ScreenState`. Refusals become
  `bad_command`, as for other commands.
- **The WebSocket:**
  - `ShopIntent` goes to `TradeService.act`. The stored blocks go out as `StoryBlock`s,
    then the `ScreenState`.
  - A `DomainError` becomes `ErrorMessage(code="bad_intent")`, and anything else becomes
    `turn_failed`, as with fight intents.

- [ ] **Step 1: Write the failing tests** in `test_trade.py`, with the test pack: a
  merchant "oda" at Wendt selling 3 potions and 1 sword, and `persuade` on the soldier.
  - `test_view_prices_and_counts`:
    - the potion at `buy_price(8, 0)`
    - the bag's potion offered at `sell_price(8, 0)`
    - the counts after a basket of `buys={"potion": 2}`
    - `total` and `problem == ""`
  - `test_basket_is_clamped`: buying 9 potions gives 3, selling 9 potions gives 2,
    selling an unknown item disappears, and a sword count of 0 shows `"sold out"`.
  - `test_compare_card_for_the_chosen_member`: a sword ware's `compare` rows for Mira
    hold `"→"`, and a member who can't wear it gets the reason as the note.
  - `test_haggle_once_a_day_moves_prices_and_saves_the_dice`:
    - The pct follows the seeded outcome, and the prices move.
    - A second haggle is refused.
    - After `state.clock.day += 1`, it is allowed again.
    - `state.dice` changed.
    - A roll block and a change line are stored.
  - `test_pay_sells_first_then_buys_all_or_nothing`:
    - Selling 2 potions pays for a sword.
    - The stock gets the potions back, and the sword is sold out.
    - The line reads exactly per the copy.
    - An unaffordable basket is refused with the problem sentence, and nothing changes.
  - `test_refusals`:
    - no merchant here
    - two merchants and none named
    - a secret merchant
    - during a fight
    - an ended game
    - a pack without persuade (when haggling)
  - **`test_play_ws.py`:** `test_shop_over_the_wire`:
    - `/shop` gives a shop `ScreenState`.
    - A look with a basket gives a view with the total.
    - A pay gives the story block, then the screen, then a `StatusLine` with the new
      purse.
    - A bad pay gives `bad_intent`, and the connection stays usable.
  - **Protocol:** 1.5, the `ShopIntent` round-trip, and the shop `ScreenState`
    round-trip.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(trade): the shop view, haggling and paying — protocol 1.5"`

---

### Task 3: The shop screen in the client

**Files:**
- Create: `packages/client/src/taleweaver_client/ui/shop.py`
- Modify: `packages/client/src/taleweaver_client/ui/play.py` (routing),
  `connection.py` (`send` takes `ShopIntent`)
- Test: `packages/client/tests/test_shop_screen.py` (new), `test_play_screen.py`,
  `tests/test_client_server.py`

**Interfaces:**
- **Pure renderers in `ui/shop.py`**, each returning `rich.text.Text`:
  - `render_column(lines, cursor, focused) -> Text`: one row per line with `name`,
    `price`, `count`, `×{basket}` when in the basket, and the note dimmed.
  - `render_card(line, view) -> Text`: the name, then `about` rows, then `compare` rows
    under `"For {member}:"`.
  - `render_basket(view) -> Text`:
    - `"Buying: … · Selling: …"`
    - the total as `"Pay 46 gold"`, `"Receive 12 gold"` or `"Even"`, plus the purse
    - the problem in red, or `done` in green
- **`class ShopScreen(Screen[None])`:**
  - Constructor: `ShopScreen(view: ShopView, send: Callable[[ShopIntent], Awaitable[None]])`
  - `update_view(view)`: it takes the view's `buys`/`sells` as its basket, keeps the
    cursor on the same item id when it's still listed, and ends waiting.
  - `show_error(text)` and `set_waiting(text="…")`, as the fight screen has.
  - **Keys:**
    - `↑`/`↓` move. `←`/`→`/`Tab` switch wares and bag.
    - `Enter`/`+` add one of the highlighted item to buys (wares) or sells (bag), and
      send `look`. `-` takes one out and sends `look`.
    - `h` sends `haggle` and `p` sends `pay`, each with the basket.
    - `m` moves to the next of `view.members` and sends `look`.
    - `Escape` leaves. With a non-empty basket, the first `Escape` shows the
      leaving-with-a-basket copy and only a second one leaves.
    - While waiting, keys that send are ignored.
- **`PlayScreen`:**
  - A shop `ScreenState` updates the open `ShopScreen`, or pushes one.
  - An `ErrorMessage` also goes to its `show_error`.
  - Story blocks land in the story underneath, as always.
  - A shop screen is never opened over a fight screen. A shop state arriving during a
    fight is ignored, though the server refuses it anyway.
  - `/shop` is sent as a command, as today.

- [ ] **Step 1: Write the failing tests.**
  - **`test_shop_screen.py`**, pure: the column rows, the card with the compare rows,
    and the basket line forms.
  - **`test_shop_screen.py`**, pilot:
    - `test_add_remove_and_switch_columns_send_looks_with_the_basket`
    - `test_haggle_pay_and_member_keys`
    - `test_escape_asks_first_with_a_basket`
    - `test_waiting_ignores_sending_keys`
    - `test_the_cursor_follows_the_item_after_an_update`
  - **`test_play_screen.py`:**
    - `test_a_shop_state_opens_and_updates_the_shop_screen`
    - `test_bad_intent_shows_on_the_shop_screen`
  - **`tests/test_client_server.py`:** `test_pilot_shops_against_the_real_server`.
    - A merchant set by a scripted `open_shop` turn.
    - `/shop`, `Enter` on the potion, then `p`. The story shows the trade line and the
      status bar's purse goes down.

- [ ] **Step 2: Run them** → FAIL (pilot waits time-boxed).

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): the shop screen"`

---

## Settled here

- **The basket is the client's input; the server's echo is the truth.** Each change is a
  `look` that returns the basket clamped to stock and to the bag. Stock is only reserved
  when the player pays. Nothing about a basket is stored on the server.
- **One typed intent per screen**: `ScreenIntent` for fights and `ShopIntent` for
  shops, rather than the spec's untyped `{intent, payload}`. 7d adds its own.
- **No picker screen.** With two merchants here and none named, `/shop` answers
  `"Which merchant? Oda, Bram"`, and the player types `/shop oda`.
- **No markup.** Every merchant charges `price_of`, moved only by the day's haggle
  (spec §18 #1).
