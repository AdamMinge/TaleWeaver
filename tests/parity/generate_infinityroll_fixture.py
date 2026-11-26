"""Record fights from InfinityRoll's own engine (run under InfinityRoll's venv only):

    uv run --project ~/Documents/projects/InfinityRoll --frozen \
        python tests/parity/generate_infinityroll_fixture.py tests/parity/infinityroll_fights.txt

Loads only InfinityRoll's built-in warhammer_fantasy pack (never user folders or config
files). Each block starts with a `# scenario ...` header that the TaleWeaver test reads to
replay exactly the same fights; the render format is InfinityRoll's golden-test format.
"""

import json
import sys
from pathlib import Path

from infinityroll.content.loader import builtin_root
from infinityroll.content.packs import find_packs, resolve_pack
from infinityroll.rules.character import from_archetype, from_creature
from infinityroll.rules.combat.engine import CombatEngine
from infinityroll.rules.combat.policy import choose_action
from infinityroll.rules.content import Archetype, Creature
from infinityroll.rules.dice import Dice

SEP = "\n\n=====\n\n"
MAX_TURNS = 400
SEEDS = (1, 2, 3, 4)


def scenarios(registry):  # type: ignore[no-untyped-def]
    archetypes = [a.id for a in registry.all_of(Archetype)]
    creatures = registry.all_of(Creature)
    level1 = [c.id for c in creatures if c.level == 1][:3]
    level3 = [c.id for c in creatures if c.level == 3][:1]
    parties = [archetypes[:4], archetypes[:1]]
    groups = [["wolf", "wolf", "goblin"], level1, level3]
    for party in parties:
        for enemies in groups:
            for seed in SEEDS:
                for chooser in ("policy", "random"):
                    yield party, enemies, seed, chooser


def header(party, enemies, seed, chooser):  # type: ignore[no-untyped-def]
    return (
        f"# scenario party={','.join(party)} enemies={','.join(enemies)} "
        f"seed={seed} chooser={chooser}"
    )


def render(engine):  # type: ignore[no-untyped-def]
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
    else:
        lines.append(f"timeout turns={engine.state.turns}")
    return "\n".join(lines)


def fight(registry, party, enemies, seed, chooser):  # type: ignore[no-untyped-def]
    heroes = [
        from_archetype(registry.get_archetype(a), f"{a}_{i}", registry.get_archetype(a).name)
        for i, a in enumerate(party)
    ]
    foes = [from_creature(registry.get_creature(c), c) for c in enemies]
    inventory = {"potion": 3} if registry.has("item", "potion") else {}
    engine = CombatEngine(
        registry,
        Dice(seed),
        heroes,
        foes,
        inventory=inventory,
        can_flee=True,
        party_controller="policy",
    )
    pick = Dice(seed + 1000)

    def random_choice(engine, actor):  # type: ignore[no-untyped-def]
        legal = engine.legal_actions(actor)
        return legal[pick.d(len(legal)) - 1]

    choose = choose_action if chooser == "policy" else random_choice
    while not engine.is_over and engine.state.turns < MAX_TURNS:
        actor = engine.next_turn()
        if actor is None:
            break
        engine.act(actor, choose(engine, actor))
    return render(engine)


def main(out: str) -> None:
    registry = resolve_pack("warhammer_fantasy", find_packs([builtin_root()])).registry
    blocks = [header(*s) + "\n" + fight(registry, *s) for s in scenarios(registry)]
    Path(out).write_text(SEP.join(blocks) + "\n", encoding="utf-8")
    print(f"wrote {len(blocks)} scenarios to {out}")


if __name__ == "__main__":
    main(sys.argv[1])
