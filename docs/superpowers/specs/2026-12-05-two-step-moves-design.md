# Two-step moves in a fight: the action, then its target

Date: 2026-12-05. Owner's request, this conversation; approved in short form.

## Intent and why

A fight lists one choice per action *and* target (`Attack Wolf A`, `Attack Wolf B`,
`Fireball on Wolf A`, …): with six foes every ability appears six times and the list runs
long. The owner wants to pick the action first (attack, a spell, an ability, an item,
defend, flee), then its target.

## Goals, non-goals, anti-goals

- Goals: each action listed once in its tab; a target step only when the action has more
  than one target to choose from; the same fight rules.
- Non-goals: no change to how the server takes a pick (still the choice index and step),
  to the engine, or to the fight replay.
- Anti-goals: an older client losing the fight screen (it keeps the flat list); a target
  step for an action with a single target.

## Approaches

- **Chosen: the server labels each choice with its action and target** (protocol 1.10);
  the client groups by action. Picking still sends the same index.
- Rejected: the client parsing labels ("on", "→") — a name can contain them.
- Rejected: separate action/target fields in the pick — rewrites the server's pick and
  replay for no gain.

## Design

- `FightChoice` gains `action: str = ""` (a grouping key: `attack`, `ability:<id>`,
  `item:<id>`, `defend`, `flee`), `action_label: str = ""` (`Attack`, the ability's
  name, `Use <item>`, `Defend`, `Flee`) and `target: str = ""` (`Wolf A`, `all foes`,
  `all allies`, `Mira`, or `""` when there is none or it is random). Protocol 1.10;
  readers ignore unknown fields, so 1.9 clients keep their flat list.
- The client, in each tab, lists each action once (its label and the first choice's
  detail); an action with several choices ends in `›`. Enter (or its digit) on an
  action with one choice picks it at once; otherwise the move box becomes
  `<action> → whom?` listing the targets (with the target's HP bar when it is a
  combatant), where ↑↓/Enter/digits pick and Esc (or Tab) goes back to the actions.
- A choice without `action` (a server before 1.10) is its own action: the old behaviour.

## Left to the builder

- Exact layout of the target rows, within the framed look.
