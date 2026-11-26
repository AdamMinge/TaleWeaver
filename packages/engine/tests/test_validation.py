from engine_helpers import make_registry
from taleweaver_engine.content import (
    Ability,
    Archetype,
    Attributes,
    Creature,
    Item,
    Status,
)
from taleweaver_engine.registry import Registry
from taleweaver_engine.validation import entry_problems, registry_problems, status_cycles


def status(id: str, applies: str) -> Status:
    return Status(id=id, effects=[{"apply_status": {"status": applies}}])


def test_clean_registry_has_no_problems() -> None:
    assert registry_problems(make_registry()) == []


def test_dangling_references_are_named() -> None:
    reg = make_registry(
        Ability(
            id="zap", target="one_enemy", effects=[{"damage": {"source": "lightning", "power": 1}}]
        )
    )
    assert registry_problems(reg) == ["zap: unknown source 'lightning'"]


def test_all_negative_is_exempt() -> None:
    cure = Ability(
        id="cure", target="one_ally", effects=[{"remove_status": {"status": "all_negative"}}]
    )
    assert registry_problems(make_registry(cure)) == []


def test_cycle_reported_once_and_budget_skipped() -> None:
    reg = make_registry(status("a", applies="b"), status("b", applies="a"))
    assert status_cycles(reg) == [("a", "b", "a")]
    assert registry_problems(reg) == ["status reference cycle a -> b -> a"]


def test_long_status_chain_does_not_recurse() -> None:
    chain = [status(f"s{i}", applies=f"s{i + 1}") for i in range(3000)]
    reg = make_registry(*chain, Status(id="s3000"))
    assert status_cycles(reg) == []


def test_required_statuses() -> None:
    problems = registry_problems(Registry())
    assert "missing required status 'guard'" in problems
    assert "missing required status 'broken'" in problems


def test_creature_references() -> None:
    wolf = Creature(
        id="wolf",
        level=1,
        attributes=Attributes(),
        abilities=["howl"],
        loot=[{"item": "pelt", "chance": 50}],
        affinities={"ice": "weak"},
    )
    assert entry_problems(wolf, make_registry()) == [
        "unknown ability 'howl' in abilities",
        "unknown item 'pelt' in loot",
        "unknown source 'ice' in affinities",
    ]


def test_archetype_gear_slot_mismatch_and_levels() -> None:
    buckler = Item(id="buckler", slot="off_hand", value=5)
    plate = Item(id="plate", slot="armor", level=3, value=50)
    hard = Ability(id="hard", level=2, target="self", effects=[{"heal": {"power": 1}}])
    hero = Archetype(
        id="hero",
        attributes=Attributes(),
        abilities=["hard"],
        equipment={"main_hand": "buckler", "armor": "plate"},
        progression={2: ["hard"], 3: ["nope"]},
    )
    problems = entry_problems(hero, make_registry(buckler, plate, hard))
    assert "starting ability 'hard' is level 2; starting abilities must be level 1" in problems
    assert "item 'buckler' has slot 'off_hand' but is equipped in 'main_hand'" in problems
    assert "starting gear 'plate' is level 3 (starting gear must be level 1)" in problems
    assert "progression level 2: 'hard' listed twice" in problems
    assert "progression level 3: unknown ability 'nope'" in problems


def test_progression_level_above_slot() -> None:
    late = Ability(id="late", level=5, target="self", effects=[{"heal": {"power": 1}}])
    hero = Archetype(id="hero", attributes=Attributes(), progression={2: ["late"]})
    assert entry_problems(hero, make_registry(late)) == [
        "progression level 2: 'late' is level 5, above 2"
    ]


def test_gm_items_need_no_value() -> None:
    item = Item(id="gen:charm", slot="accessory", modifiers={"wits": 1})
    assert entry_problems(item, make_registry(), require_value=False) == []
    assert entry_problems(item, make_registry()) == ["missing value"]


def test_budget_problem_is_reported() -> None:
    big = Ability(
        id="big", target="one_enemy", effects=[{"damage": {"source": "fire", "power": 30}}]
    )
    (problem,) = entry_problems(big, make_registry())
    assert problem.startswith("30.0/14.0 points, over budget")


def test_origin_prefix() -> None:
    reg = make_registry(
        Ability(id="zap", target="one_enemy", effects=[{"damage": {"source": "ice", "power": 1}}])
    )
    problems = registry_problems(reg, origin=lambda kind, id: "core/abilities.yaml: ")
    assert problems == ["core/abilities.yaml: zap: unknown source 'ice'"]


def test_single_entry_validation_reports_status_cycles() -> None:
    reg = make_registry(status("a", applies="b"), status("b", applies="a"))
    self_loop = status("loop", applies="loop")
    assert entry_problems(self_loop, make_registry()) == ["status reference cycle loop -> loop"]
    curse = Ability(id="curse", target="one_enemy", effects=[{"apply_status": {"status": "a"}}])
    assert entry_problems(curse, reg) == ["status reference cycle a -> b -> a"]
    # Whole-registry checks still report each cycle once, not per entry.
    assert registry_problems(reg) == ["status reference cycle a -> b -> a"]
