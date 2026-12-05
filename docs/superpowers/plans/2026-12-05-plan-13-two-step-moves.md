# Plan 13: two-step moves in a fight

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** a fight lists each action once and asks for its target in a second step.

**Architecture:** the server tags each `FightChoice` with its action and target
(protocol 1.10); the client's fight screen groups choices by action and opens a target
step only when an action has several choices. Picking still sends the choice's index.

**Tech Stack:** the workspace as is.

**Spec:** `docs/superpowers/specs/2026-12-05-two-step-moves-design.md`.

## Global Constraints

- No change to the engine, the pick intent, or the replay.
- `FightChoice.action`, `action_label`, `target` default to `""`; 1.9 clients ignore them.
- A choice without `action` is its own action (a 1.9 server).
- Finish every task with the full `uv run pytest -q`, printing the FAILED lines.

## Review Focus

1. Abilities that target self, all foes, all allies or a random foe: one choice, no
   target step.
2. A revive offered only on fallen allies: its targets are the fallen.
3. The view refreshing while the target step is open (a reconnect, the next step): the
   step closes if its action is gone, and the cursor stays in range.
4. Digits in each step pick within that step.
5. An item with one ally left in the party: no target step.

---

### Task 1: The server tags each choice

**Files:** `packages/protocol/src/taleweaver_protocol/play.py` (`FightChoice`),
`version.py` (`"1.10"`); `packages/server/src/taleweaver_server/application/fight.py`
(`_choice`, a `_target_of(engine, actor, targets) -> str` sharing `_aimed`'s wording);
tests `packages/protocol/tests/test_version.py`, `test_messages.py`,
`packages/server/tests/test_fight.py`

- [ ] **Step 1: failing tests:** `test_choices_carry_their_action_and_target` (an
  arena fight with two wolves: the two attacks share `action == "attack"`,
  `action_label == "Attack"`, targets `Wolf A`/`Wolf B` (as the view names them);
  Defend and Flee have `target == ""`; an all-foes ability has `target == "all foes"`);
  protocol `test_fight_choice_action_fields_default_empty` and the version `1.10`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat: fight choices carry their action and target (protocol 1.10)`

### Task 2: The client picks the action, then its target

**Files:** `packages/client/src/taleweaver_client/term/screens/fight.py`; test
`packages/client/tests/test_term_fight.py`

**Interfaces:** `group_actions(choices: list[FightChoice]) -> list[list[FightChoice]]`
(in order of first appearance; a choice with `action == ""` is its own group); the
screen gains `self.aiming: str | None` (the action key whose targets are shown) and a
target cursor.

- [ ] **Step 1: failing tests:**
  - `test_each_action_is_listed_once` (two attacks and two Fireballs show one `Attack ›`
    and one `Fireball ›`; Defend has no `›`).
  - `test_enter_on_a_single_target_action_picks_it` (Defend sends its index at once).
  - `test_enter_opens_the_targets_and_enter_picks_one` (Attack → `Attack → whom?` with
    `Wolf A`, `Wolf B` and HP bars; Down, Enter sends Wolf B's attack index and step).
  - `test_escape_goes_back_from_the_targets` (Esc closes the target step; Esc again is
    refused until the outcome, as today).
  - `test_digits_pick_within_each_step` (`1` opens Attack's targets, `2` picks Wolf B).
  - `test_a_view_without_action_fields_keeps_the_flat_list` (1.9 server).
  - `test_a_new_view_closes_a_target_step_whose_action_is_gone`.
- [ ] **Step 2: run** → FAIL. **Step 3: implement.** **Step 4: gate** → PASS.
- [ ] **Step 5: commit** `feat(client): pick the action, then its target`
