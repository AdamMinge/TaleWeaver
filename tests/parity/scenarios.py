"""Shared by the parity and golden tests: scenarios from the fixture headers, TaleWeaver
fights, and InfinityRoll's golden render format."""

import json
from dataclasses import dataclass
from pathlib import Path

from taleweaver_engine.character import from_archetype, from_creature
from taleweaver_engine.combat import Action, Combatant, CombatEngine, choose_action
from taleweaver_engine.content import Archetype, Creature
from taleweaver_engine.dice import Dice
from taleweaver_engine.registry import Registry

SEP = "\n\n=====\n\n"
MAX_TURNS = 400
PARITY_FIXTURE = Path(__file__).parent / "infinityroll_fights.txt"


@dataclass(frozen=True)
class Scenario:
    party: tuple[str, ...]
    enemies: tuple[str, ...]
    seed: int
    chooser: str

    @property
    def header(self) -> str:
        return (
            f"# scenario party={','.join(self.party)} enemies={','.join(self.enemies)} "
            f"seed={self.seed} chooser={self.chooser}"
        )


def parse_header(line: str) -> Scenario:
    fields = dict(part.split("=", 1) for part in line.removeprefix("# scenario ").split(" "))
    return Scenario(
        party=tuple(fields["party"].split(",")),
        enemies=tuple(fields["enemies"].split(",")),
        seed=int(fields["seed"]),
        chooser=fields["chooser"],
    )


def fixture_blocks() -> list[str]:
    return PARITY_FIXTURE.read_text(encoding="utf-8").rstrip("\n").split(SEP)


def fixture_scenarios() -> list[Scenario]:
    return [parse_header(block.split("\n", 1)[0]) for block in fixture_blocks()]


def fight(registry: Registry, s: Scenario) -> CombatEngine:
    heroes = [
        from_archetype(registry.get(Archetype, a), f"{a}_{i}", registry.get(Archetype, a).name)
        for i, a in enumerate(s.party)
    ]
    foes = [from_creature(registry.get(Creature, c), c) for c in s.enemies]
    inventory = {"potion": 3} if registry.has("item", "potion") else {}
    engine = CombatEngine(
        registry,
        Dice(s.seed),
        heroes,
        foes,
        inventory=inventory,
        can_flee=True,
        party_controller="policy",
    )
    pick = Dice(s.seed + 1000)

    def random_choice(engine: CombatEngine, actor: Combatant) -> Action:
        legal = engine.legal_actions(actor)
        return legal[pick.d(len(legal)) - 1]

    choose = choose_action if s.chooser == "policy" else random_choice
    while not engine.is_over and engine.state.turns < MAX_TURNS:
        actor = engine.next_turn()
        if actor is None:
            break
        engine.act(actor, choose(engine, actor))
    return engine


def render(engine: CombatEngine, *, with_coins: bool = False) -> str:
    lines = [
        f"{e.kind}|{e.text}|{json.dumps(e.data, sort_keys=True, default=str)}"
        for e in engine.state.log
    ]
    if engine.is_over:
        r = engine.result()
        lines.append(f"outcome={r.outcome} xp={r.xp} loot={list(r.loot)} turns={r.turns}")
        lines.append(" ".join(f"{s.id} {s.hp}/{s.mp}" for s in r.party))
        lines.append(f"inventory={sorted(r.inventory.items())}")
        lines.append(f"known_affinities={sorted(r.known_affinities)}")
        if with_coins:
            lines.append(f"coins={r.coins}")
    else:
        lines.append(f"timeout turns={engine.state.turns}")
    return "\n".join(lines)
