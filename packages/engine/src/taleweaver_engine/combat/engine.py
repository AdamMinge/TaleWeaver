"""The combat engine: drives the timeline and resolves actions for one fight."""

from collections import Counter
from collections.abc import Mapping, Sequence

from ..character import CharacterSheet
from ..content import Ability, Item, Status
from ..dice import Dice
from ..effects import EffectBase, EscapeEffect
from ..registry import BROKEN_STATUS, Registry
from . import timeline
from .actions import (
    AbilityAction,
    Action,
    AttackAction,
    DefendAction,
    FleeAction,
    IllegalActionError,
    ItemAction,
)
from .apply import tick_statuses
from .combatant import Combatant, Controller
from .handlers import TurnContext, perform
from .results import CombatResult, build_result
from .state import CombatEvent, CombatState
from .statuses import add_status, decrement_statuses, has_skip_turn
from .targeting import targets_for

SKIP_DELAY = 100
BREAK_PUSHBACK = 30
MAX_LOOP = 10_000


class CombatEngine:
    def __init__(  # noqa: PLR0913 - a fight's whole setup
        self,
        registry: Registry,
        dice: Dice,
        party: list[CharacterSheet],
        enemies: list[CharacterSheet],
        *,
        inventory: Mapping[str, int] | None = None,
        can_flee: bool = True,
        party_controller: Controller = "player",
    ) -> None:
        self.registry = registry
        self.dice = dice
        combatants = [Combatant.from_sheet(s, "party", registry, party_controller) for s in party]
        combatants += self._build_enemies(enemies)
        self.state = CombatState(
            combatants=combatants, inventory=dict(inventory or {}), can_flee=can_flee
        )
        self._outcome_emitted = False
        self._result: CombatResult | None = None
        timeline.initial_schedule(combatants, dice)
        self._check_end()  # a side already down (e.g. a defeated party) ends the fight at once

    def _build_enemies(self, enemies: list[CharacterSheet]) -> list[Combatant]:
        kind_of = [s.creature_id or s.id for s in enemies]
        shared = {k for k, n in Counter(kind_of).items() if n > 1}
        id_counts: Counter[str] = Counter()
        letter_counts: Counter[str] = Counter()
        out: list[Combatant] = []
        for sheet, kind in zip(enemies, kind_of, strict=True):
            c = Combatant.from_sheet(sheet, "enemy", self.registry, "policy")
            id_counts[sheet.id] += 1
            c.id = f"{sheet.id}#{id_counts[sheet.id]}"
            if kind in shared:
                c.name = f"{sheet.name} {chr(ord('A') + letter_counts[kind])}"
                letter_counts[kind] += 1
            out.append(c)
        return out

    @property
    def is_over(self) -> bool:
        return self.state.outcome is not None

    def preview(self, n: int = 8) -> list[str]:
        return timeline.preview(self.state.combatants, n)

    def abilities_of(self, actor: Combatant) -> list[str]:
        ids = list(actor.sheet.abilities)
        for item_id in actor.sheet.equipment.values():
            ids += self.registry.get(Item, item_id).grants
        return list(dict.fromkeys(ids))

    def legal_actions(self, actor: Combatant) -> list[Action]:
        if self.is_over or not actor.alive:
            return []
        actions: list[Action] = [AttackAction(c.id) for c in self.state.opponents_of(actor)]
        for ability_id in self.abilities_of(actor):
            ability = self.registry.get(Ability, ability_id)
            cost = ability.cost
            if actor.mp < cost.mp or actor.hp <= cost.hp:
                continue
            if actor.cooldowns.get(ability_id, 0) > 0 or self._futile_escape(ability.effects):
                continue
            for targets in targets_for(self.state, actor, ability.target, ability.effects):
                actions.append(AbilityAction(ability_id, targets))
        if actor.side == "party":
            for item_id, count in self.state.inventory.items():
                if count <= 0:
                    continue
                use = self.registry.get(Item, item_id).use
                if use is None or self._futile_escape(use.effects):
                    continue
                for targets in targets_for(self.state, actor, use.target, use.effects):
                    actions.append(ItemAction(item_id, targets))
        actions.append(DefendAction())
        if actor.side == "party" and self.state.can_flee:
            actions.append(FleeAction())
        return actions

    def _futile_escape(self, effects: Sequence[EffectBase]) -> bool:
        """An escape can't work in a fight that forbids fleeing: don't offer (and waste) it."""
        return not self.state.can_flee and any(isinstance(e, EscapeEffect) for e in effects)

    def next_turn(self) -> Combatant | None:
        """The next combatant to act (after start-of-turn effects and skips), or None."""
        state = self.state
        for _ in range(MAX_LOOP):
            if self.is_over:
                return None
            actor = timeline.next_actor(state.combatants)
            if actor is None:
                self._check_end()
                return None
            now = actor.next_turn_at
            state.now = max(state.now, now)
            for key, value in actor.cooldowns.items():
                actor.cooldowns[key] = max(0, value - 1)
            tick_statuses(state, self.dice, self.registry, actor, "turn_start")
            if not actor.alive:
                self._check_end()
                continue
            skip = has_skip_turn(actor)
            decrement_statuses(state, actor)
            if skip:
                state.emit("skip", f"{actor.name} cannot act.", actor=actor.id)
                timeline.schedule_after_action(actor, now, SKIP_DELAY)
                continue
            return actor
        raise RuntimeError(f"combat loop exceeded {MAX_LOOP} iterations")

    def act(self, actor: Combatant, action: Action) -> list[CombatEvent]:
        if action not in self.legal_actions(actor):
            raise IllegalActionError(f"{action!r} is not legal for {actor.id}")
        state = self.state
        start = len(state.log)
        now = state.now
        weak_targets: list[Combatant] = []
        delay = perform(action, TurnContext(state, self.registry, self.dice, actor, weak_targets))
        if weak_targets:
            delay //= 2
            seen: set[str] = set()
            broken = self.registry.get(Status, BROKEN_STATUS)
            for target in weak_targets:
                if target.id in seen or not target.alive or target.has_status(BROKEN_STATUS):
                    continue
                seen.add(target.id)
                add_status(state, target, broken, 1)
                timeline.push_back(target, BREAK_PUSHBACK, now)
                state.emit("broken", f"{target.name} is Broken!", target=target.id)
        if actor.alive:
            tick_statuses(state, self.dice, self.registry, actor, "turn_end")
        timeline.schedule_after_action(actor, now, delay)
        state.turns += 1
        self._check_end()
        return state.log[start:]

    def _check_end(self) -> None:
        state = self.state
        if state.outcome is None:
            if not any(c.alive for c in state.combatants if c.side == "enemy"):
                state.outcome = "victory"
            elif not any(c.alive for c in state.combatants if c.side == "party"):
                state.outcome = "defeat"
        if state.outcome is not None and not self._outcome_emitted:
            self._outcome_emitted = True
            state.emit("outcome", f"Combat ends: {state.outcome}.", outcome=state.outcome)

    def result(self) -> CombatResult:
        """The fight's result (rolled once: loot and coin use the dice)."""
        if self._result is None:
            self._result = build_result(self.state, self.registry, self.dice)
        return self._result
