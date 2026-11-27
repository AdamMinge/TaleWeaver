# Plan 7d: Gear, Level-Up and Camp — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The last mechanic screens of milestone 7.
- **Gear** (`/gear [who]`): one member's worn slots beside the party's bag.
  - `Enter` wears an item, drinks it, or takes it off, at once.
  - Each change leaves a story line.
  - `[`/`]` switch member.
  - The loot screen gains `g`, which goes to the gear screen to wear or drink what
    dropped.
- **Level-up** (`/levelup [who]`): stage attribute raises, skill ranks and abilities, see
  the stats "before → after", then save it all at once or nothing. `/raise <attribute>
  [who]`, `/train <skill> [who]` and `/learn <ability> [on who]` spend one point
  straight away.
- **Camp** (`/camp`): the party at a glance, with HP, MP, XP to the next level and points
  to spend.
  - `g` and `l` go to gear and level-up for the highlighted member.
  - `r` rests, sent as an ordinary action, so the GM judges whether it's safe.

**Architecture:** This is the last of milestone 7's four plans (7a, 7b and 7c are
merged).
- **Server:**
  - `application/gear.py` builds `GearView` and applies `GearIntent`s with the engine's
    `equip`, `unequip` and `use_outside_combat`.
  - `application/levelup.py` builds `LevelUpView`, applies `LevelUpIntent`s with
    `LevelPlan`/`apply_plan`, and builds `CampView`.
  - The commands `/gear`, `/levelup` and `/camp` answer with a `ScreenState`.
    `/raise`, `/train` and `/learn` answer with the story line they stored.
- **Client:** `GearScreen`, `LevelUpScreen` and `CampScreen`, routed by `PlayScreen` like
  the shop. Screens never open screens. The loot and camp screens dismiss with a choice
  (`"gear"`, `"levelup"`, `"rest"`), and the play screen acts on it.
- **Protocol 1.6** is additive. `OLDEST_CLIENT` becomes `(1, 6)`.

**Tech Stack:** `taleweaver_engine.equipment` (`equip`, `unequip`, `can_equip`,
`preview`, `preview_unequip`, `stat_numbers`, `usable_outside_combat`,
`use_outside_combat`, `EquipmentError`), `taleweaver_engine.levelling` (`LevelPlan`,
`apply_plan`, `spendable`), `taleweaver_engine.progression` (`learnable`, `xp_to_next`,
`MAX_ATTRIBUTE`, `MAX_SKILL_RANK`, `ProgressionError`), and Textual 8.

**Spec:** `docs/superpowers/specs/2026-11-26-taleweaver-design.md`:
- §7: levelling is a staged plan that applies entirely or not at all
- §9: gear, levelling and camp
- §11: thin client, with "before → after" previews computed by the server
- §12: modal screens routed by the play screen; keys that avoid Windows Terminal's

## Global Constraints

- **Gear changes act at once,** one unit of work each, under `lock_game`:
  - Wearing takes the item from the bag and puts back whatever it displaced.
  - Taking off puts the item in the bag.
  - Drinking takes one from the bag.

  Each writes one change line in the story at the current turn number:
  - `"{name} wears {item}."` or `"{name} wears {item}; {old} goes back in the bag."`
  - `"{name} takes off {item}."`
  - `"{name} drinks {item}: +10 HP."` (the engine's `Used.text`)

  `EquipmentError` becomes a `GearError` with the engine's sentence.
- **Level-up saves all or nothing.** `apply_plan` either succeeds or raises
  `ProgressionError`, and that sentence is the view's `problem`.
  - The saved line reads `"{name}: Might 4→5, melee 2→3, learns Cleave."` (from
    `apply_plan`'s changes).
  - `/raise`, `/train` and `/learn` are one-step plans with the same line.
- **Not during a fight, and not in an ended game:** every intent and command here refuses
  with `"Not during a fight."` or `"This story has ended."`.
- **Members** are named as `/sheet` names them, through `member(world, args)`. A fallen
  member (HP 0) may still change gear and level up.
- **Camp rest** sends `Action(text="We make camp and rest.")` through the normal turn. The
  GM decides with `rest` (or an ambush). No new server path.
- **The side panel:** the Gear tab's panel moves to `/worn [who]`. The client fetches the
  Gear tab with `worn`, and `/gear` opens the screen.
- **Keys** are all free in Windows Terminal:
  - `↑`/`↓`, `←`/`→`/`Tab`, `Enter`, `+`/`-`
  - `[`/`]` (switch member)
  - `s` (save), `g`/`l`/`r` (camp), `g` (loot)
  - `Escape`
- **Copy** (exact strings):
  - the gear help: `"↑↓ choose · ←→ worn/bag · Enter wear/drink/take off · [ ] member · Esc close"`
  - the level-up help: `"↑↓ choose · Tab section · + add · - remove · s save · [ ] member · Esc cancel"`
  - leaving level-up with choices staged: `"Leave without saving? Esc again to leave."`
  - the camp help: `"↑↓ member · g gear · l level up · r rest · Esc close"`
  - the loot help gains `" · g gear"`
- **The gate:** finish every task with the full `uv run pytest -q`.

## Review Focus

1. **Gear and HP.**
   - Taking off armour that holds a wounded member up is refused by the engine ("too hurt
     for that change of gear"). The view shows the refusal, and nothing changes.
   - Drinking at full HP is refused with the engine's sentence.
2. **Items that are worn elsewhere or have run out.**
   - A forged wear of an item not in the bag, or a take-off of an empty slot, is refused.
     The bag never goes below zero.
   - Two members can't wear the same single item.
3. **Staged level-up plans that don't fit.**
   - More raises than points, or a skill past rank 5: the view shows `problem` and saving
     is refused.
   - An attribute already at 10, or an ability not learnable, has its row marked so it
     can't be added.
   - Unknown keys in a forged intent are refused.
4. **Points across members.** Each member's points are their own. Switching member
   clears the staged plan, and the view always shows the chosen member's points.
5. **Screen routing.**
   - Camp → gear → back, and loot → gear, never open a screen over another.
   - A fight starting (a camp rest ambushed) closes nothing by itself, and the fight
     screen opens over the play screen once the camp has closed for the rest.

---

### Task 1: Gear on the server, and protocol 1.6

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py`, `version.py` (1.6, with
  the history comment brought up to date), `__init__.py`
- Create: `packages/server/src/taleweaver_server/application/gear.py`
- Modify:
  - `application/commands.py`: `/gear` becomes a `GearCommand` screen command, and the
    old gear panel becomes `/worn [who]`
  - `entrypoints/api/play.py`: routes `GearIntent`, `OLDEST_CLIENT = (1, 6)`
  - `entrypoints/wiring.py`: `Services.gear`
- Test: protocol tests, `packages/server/tests/test_gear.py` (new),
  `test_commands.py`, `test_play_ws.py`

**Interfaces (protocol 1.6):**
- `class GearIntent(WireModel)`:
  - `type: Literal["gear"] = "gear"`
  - `member: str`
  - `action: Literal["look", "wear", "take_off", "use"]`
  - `item: str = ""` (for wear and use)
  - `slot: str = ""` (for take_off)

  It joins `ClientMessage`.
- `class WornLine(WireModel)`:
  - `slot: str` (the `Slot` value), `label: str` (`"Main hand"`)
  - `item: str` (`""` when empty), `name: str`
  - `about: list[tuple[str, str]]`
  - `compare: list[tuple[str, str]]`: what taking it off changes
    (`preview_unequip`)
- `class GearLine(WireModel)`:
  - `item: str`, `name: str`, `count: int`
  - `action: Literal["wear", "drink", ""]`
  - `note: str`: `can_equip`'s reason, `"only in a fight"`, or `""`
  - `about: list[tuple[str, str]]`
  - `compare: list[tuple[str, str]]`: wearing it (`preview`)
- `class GearView(WireModel)`:
  - `kind: Literal["gear"] = "gear"`
  - `member: str`, `members: list[tuple[str, str]]`
  - `worn: list[WornLine]`: the four `WEARABLE` slots, in order
  - `bag: list[GearLine]`: by name
  - `stats: list[tuple[str, str]]`: `stat_numbers`
  - `hp: str`: `"30/44"`
  - `mp: str`
  - `done: str`
- `ScreenState` gains `"gear"`, and `view` gains `GearView`.
- **`application/gear.py`:**
  - `gear_view(world, member_id, *, done="") -> GearView`
  - `class GearError(DomainError)`
  - `class GearService(uow_factory, clock)`:
    `async act(game_id, owner_id, intent) -> TradeStep`-like `GearStep(screen, blocks)`
  - `class GearCommand`: `/gear [who]`

- [ ] **Step 1: Write the failing tests** in `test_gear.py` (the test pack: Mira wears a
  sword and carries 2 potions, plus the axe from 7c's content):
  - `test_view_lists_slots_bag_and_stats`
  - `test_wear_swaps_and_puts_the_old_item_back`: the axe is worn and the sword goes to
    the bag. The line reads exactly per the copy, and the stats move.
  - `test_take_off_and_drink`:
    - Taking off the sword puts it in the bag.
    - Drinking at full HP is refused.
    - After setting HP to 10, drinking gives `"Mira drinks Potion: +10 HP."`, and the bag
      goes 2→1.
  - `test_refusals`:
    - wearing an item not in the bag
    - taking off an empty slot
    - wearing the level-3 great axe (`"needs level 3 …"`)
    - an unknown member
    - during a fight
    - an ended game
  - `test_too_hurt_to_take_off`: armour giving +HP, with HP at 1, is refused with the
    engine's sentence, and nothing changes. The test content adds `{kind: item, id: mail,
    slot: armor, value: 20, modifiers: {max_hp: 10}}`.
  - **`test_commands.py`:** `/worn` answers the old gear panel; `/gear` answers a
    `ScreenState`.
  - **`test_play_ws.py`:** `test_gear_over_the_wire`. `/gear`, then wear, gives the story
    block, the screen and a status line.
  - **Protocol:** 1.6, and round-trips for the intent and the screen.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(gear): wear, take off and drink from the gear screen — protocol 1.6"`

---

### Task 2: Level-up and camp on the server

**Files:**
- Modify: `packages/protocol/src/taleweaver_protocol/play.py`, `__init__.py`
- Create: `packages/server/src/taleweaver_server/application/levelup.py`
- Modify:
  - `application/commands.py`: `/levelup`, `/raise`, `/train`, `/learn`, `/camp`
  - `entrypoints/api/play.py`: routes `LevelUpIntent`
  - `entrypoints/wiring.py`
- Test: protocol tests, `packages/server/tests/test_levelup.py` (new), `test_play_ws.py`

**Interfaces:**
- `class LevelUpIntent(WireModel)`:
  - `type: Literal["levelup"] = "levelup"`
  - `member: str`
  - `action: Literal["look", "save"]`
  - `raises: dict[str, int] = {}`, `ranks: dict[str, int] = {}`
  - `learn: list[str] = []`
- `class LevelRow(WireModel)`:
  - `id: str`, `name: str`
  - `value: int`: the current value or rank, and 0 for abilities
  - `staged: int`
  - `can_add: bool`
  - `note: str`: `"max"`, `"needs level 3"`, the ability's cost and description, or `""`
- `class LevelUpView(WireModel)`:
  - `kind: Literal["levelup"] = "levelup"`
  - `member: str`, `members: list[tuple[str, str]]`
  - `level: int`, `xp: str` (`"40/100"`)
  - `attribute_points: int`, `skill_points: int`, `ability_picks: int`: left after the
    staged plan
  - `attributes: list[LevelRow]`: the five, in `Attribute` order
  - `skills: list[LevelRow]`: every skill in the registry, by name
  - `abilities: list[LevelRow]`: `learnable`, in its order
  - `raises`, `ranks`, `learn`: the staged plan as taken
  - `preview: list[tuple[str, str]]`: `(label, "before → after")` from `stat_numbers` of
    the sheet before and after the plan, changes only
  - `problem: str`: `""`, or the `ProgressionError` sentence
  - `done: str`
- `class CampMember(WireModel)`:
  - `id: str`, `name: str`, `level: int`
  - `hp: str`, `mp: str`, `xp: str`
  - `points: int` (`spendable`)
  - `down: bool`
- `class CampView(WireModel)`:
  - `kind: Literal["camp"] = "camp"`
  - `members: list[CampMember]`
  - `when: str` (`"Day 3, 18:00"`), `place: str` (the known place name, or `""`)
  - `usable: list[str]`: bag items usable outside a fight, `"Potion ×2"`
- `ScreenState` gains `"levelup"` and `"camp"`, and `view` gains both views.
- **`application/levelup.py`:**
  - `levelup_view(world, member_id, plan_parts, *, done="") -> LevelUpView`. Rows can't be
    added once the matching points are used up or at the cap. A forged unknown attribute,
    skill or ability becomes `problem`.
  - `class LevelUpService`: `act` (look or save), returning `(screen, blocks)`
  - `camp_view(world) -> CampView`
  - Commands: `LevelUpCommand` (`/levelup [who]`), `CampCommand` (`/camp`), and
    `/raise <attribute> [who]`, `/train <skill> [who]`, `/learn <ability> [on who]`.
    The last three store the line and answer with it as a `StoryBlock`.

- [ ] **Step 1: Write the failing tests** in `test_levelup.py`. Give Mira 2 attribute
  points, 2 skill points and 1 ability pick, and make cleave learnable through
  `known_abilities`.
  - `test_view_counts_points_and_previews_a_staged_plan`:
    - `raises={"might": 2}` leaves 0 attribute points.
    - `preview` has `("Max hp", "… → …")`, or whichever stat might moves.
    - The might row has `staged=2` and `can_add=False`.
  - `test_save_applies_all_and_stores_the_line`: the line reads
    `"Mira: Might 4→6, melee 2→3, learns Cleave."`, and the sheet and points change.
  - `test_a_plan_that_does_not_fit_saves_nothing`: 3 raises with 2 points gives the
    problem `"no attribute points left"`, saving is refused, and the sheet is unchanged.
  - `test_caps_and_unknowns`:
    - an attribute at 10 has `can_add=False` and note `"max"`
    - an unknown skill key gives a problem
  - `test_switching_member_shows_their_points`
  - `test_raise_train_learn_commands`:
    - Each stores one line and answers it.
    - `/raise might` with no points gives `bad_command` `"no attribute points left"`.
  - `test_camp_view`: the members' HP, XP and points, `"Day 1, 08:00"`, and
    `usable == ["Potion ×2"]`.
  - `test_refusals_during_a_fight_and_after_the_end`
  - **`test_play_ws.py`:** `test_levelup_over_the_wire` (look, save, then the story block
    and the screen) and `test_camp_command`.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(levelup): staged level-up, one-point commands, and the camp view"`

---

### Task 3: The gear screen in the client, and loot → gear

**Files:**
- Create: `packages/client/src/taleweaver_client/ui/gear.py`
- Modify:
  - `ui/loot.py`: `g` dismisses with `"gear"`
  - `ui/play.py`: routing, the loot choice, and the side panel's Gear tab fetching `worn`
  - `connection.py`: `send` takes `GearIntent`
  - `ui/side_panel.py`, if the tab-to-command mapping lives there
- Test: `packages/client/tests/test_gear_screen.py` (new), `test_play_screen.py`,
  `test_fight_screen.py` (loot), `tests/test_client_server.py`

**Interfaces:**
- **`GearScreen(view, send)`:**
  - Two columns: worn slots and the bag, each row with its name and note.
  - A card for the highlighted row: `about`, then the `compare` rows under
    `"If worn:"` or `"If taken off:"`.
  - The member's stats, HP and MP, and the done line.
  - **Keys:**
    - `↑`/`↓` and `←`/`→`/`Tab` move.
    - `Enter` acts on the highlighted row: take off (worn), wear (bag, action `wear`),
      or drink (bag, action `drink`).
    - `[`/`]` send a `look` for the previous or next member.
    - `Escape` closes.
  - `update_view`, `show_error` and `set_waiting`, plus `resync()` for reconnects, as on
    the shop screen.
- **`LootScreen`:** `g` dismisses with the result `"gear"`, and the help line ends
  `" · g gear"`.
- **`PlayScreen`:**
  - A gear `ScreenState` updates the open `GearScreen`, or pushes one (never over a
    fight).
  - A loot screen dismissed with `"gear"` sends `Command(name="gear")`.
  - Errors also go to the open gear screen.
  - A reconnect resyncs it.
  - `TAB_COMMANDS = {"gear": "worn"}`: the tab fetch sends `worn` for the Gear tab, and
    other tabs keep their own name.

- [ ] **Step 1: Write the failing tests.**
  - **`test_gear_screen.py`:**
    - pure renderers
    - `test_enter_acts_per_row_and_column`
    - `test_member_keys_send_looks`
    - `test_waiting_ignores_keys`
  - **`test_play_screen.py`:**
    - `test_a_gear_state_opens_the_gear_screen`
    - `test_loot_g_opens_gear` (loot dismissed with `"gear"` sends `/gear`)
    - `test_the_gear_tab_fetches_worn`
  - **`tests/test_client_server.py`:** `test_pilot_wears_gear_against_the_real_server`.
    `/gear`, then `→`, `Enter` on the potion with HP lowered, and the story shows the
    drink line.

- [ ] **Step 2: Run them** → FAIL (pilot waits time-boxed).

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): the gear screen, and gear from the loot screen"`

---

### Task 4: The level-up and camp screens in the client

**Files:**
- Create: `packages/client/src/taleweaver_client/ui/levelup.py`, `ui/camp.py`
- Modify: `ui/play.py` (routing, camp choices), `connection.py` (`LevelUpIntent`)
- Test: `packages/client/tests/test_levelup_screen.py` (new), `test_camp_screen.py`
  (new), `test_play_screen.py`, `tests/test_client_server.py`

**Interfaces:**
- **`LevelUpScreen(view, send)`:**
  - Three sections (attributes, skills, abilities). Each row shows its value, the staged
    `+n`, and the note dimmed when it can't be added.
  - The points left, the preview rows, and the problem or done line.
  - **Keys:**
    - `↑`/`↓` move. `Tab` switches section.
    - `+`/`Enter` stage one and `-` unstage one, sending `look` with the whole plan.
    - `s` sends `save`.
    - `[`/`]` switch member, which sends `look` with an empty plan.
    - `Escape` leaves. With anything staged, the first `Escape` shows the
      leaving-with-choices copy.
  - `update_view` takes the view's staged plan as its own.
- **`CampScreen(view)`:**
  - One row per member: name, level, HP, MP, XP, `"2 points"` when above 0, and
    `"down"`.
  - The time and place line, and the usable items line.
  - **Keys:** `↑`/`↓` choose a member. `g`, `l` and `r` dismiss with
    `("gear", member_id)`, `("levelup", member_id)` or `("rest", "")`. `Escape`
    dismisses with `None`.
- **`PlayScreen`:**
  - Level-up and camp states open or update their screens.
  - The camp's result: gear sends `Command("gear", [member name])`, levelup sends
    `Command("levelup", [member name])`, and rest sends
    `Action("We make camp and rest.")` through the normal send, so it's busy and
    streamed.

- [ ] **Step 1: Write the failing tests.**
  - **`test_levelup_screen.py`:**
    - pure renderers
    - `test_plus_minus_tab_and_save_send_the_plan`
    - `test_escape_asks_first_with_choices`
    - `test_member_switch_clears_the_plan`
  - **`test_camp_screen.py`:**
    - pure rows
    - `test_camp_keys_dismiss_with_choices`
  - **`test_play_screen.py`:**
    - `test_camp_choices_route`, covering:
      - gear, which sends `/gear <name>`
      - level-up, which sends `/levelup <name>`
      - rest, which sends the rest `Action` and marks the play screen busy
  - **`tests/test_client_server.py`:** `test_pilot_levels_up_against_the_real_server`.
    The hero has points from a scripted fight win or a test-set sheet. `/levelup`,
    `+` on might, then `s`, and the story shows the line.

- [ ] **Step 2: Run them** → FAIL.

- [ ] **Step 3: Implement.**

- [ ] **Step 4: Run the whole gate** → PASS.

- [ ] **Step 5: Commit**
  `git commit -m "feat(client): the level-up and camp screens"`

---

## Settled here

- **Gear acts at once; level-up is staged.** This is InfinityRoll's split: a gear change
  is one obvious step with its own line, while spending points is a plan to look over
  before saving (spec §7).
- **Camp rest is an ordinary action.** The GM decides whether the party can rest there,
  so it goes through the turn, rather than a server rule that would sidestep the GM.
- **Screens hand back choices.** Loot → gear and camp → gear/level-up go through the play
  screen, by sending the command. The camp doesn't come back by itself after a
  sub-screen; `/camp` reopens it.
- **`/gear` is the screen; `/worn` is the panel.** The side panel's Gear tab keeps working
  through `/worn`.
