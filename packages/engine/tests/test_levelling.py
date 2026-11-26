import pytest
from engine_helpers import make_registry
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import Ability, Archetype, Attributes, Skill
from taleweaver_engine.levelling import LevelPlan, apply_plan, auto_build, spendable
from taleweaver_engine.progression import ProgressionError

ARCH = Archetype(id="soldier", attributes=Attributes(), progression={2: ["bash"]})
REG = make_registry(
    Skill(id="melee", attribute="might"),
    Skill(id="lore", attribute="wits"),
    Ability(
        id="bash",
        name="Shield Bash",
        level=2,
        target="one_enemy",
        effects=[{"damage": {"source": "blunt", "power": 4}}],
    ),
    ARCH,
)


def hero(**update: object) -> CharacterSheet:
    base = CharacterSheet(
        id="h",
        name="H",
        level=2,
        archetype="soldier",
        attributes=Attributes(might=4, agility=2),
        skills={"melee": 2},
        attribute_points=2,
        skill_points=2,
        ability_picks=1,
    )
    return base.model_copy(update=update)


def test_apply_plan_reports_changes() -> None:
    plan = LevelPlan(raises={"might": 2}, ranks={"melee": 1}, learn=["bash"])
    new, changes = apply_plan(hero(), plan, REG)
    assert changes == ["Might 4→6", "melee 2→3", "learns Shield Bash"]
    assert (new.attribute_points, new.skill_points, new.ability_picks) == (0, 1, 0)


def test_apply_plan_is_atomic() -> None:
    sheet = hero()
    with pytest.raises(ProgressionError):
        apply_plan(sheet, LevelPlan(raises={"might": 1}, learn=["ghost"]), REG)
    assert sheet == hero()


def test_apply_plan_keeps_missing_hp_when_might_rises() -> None:
    new, _ = apply_plan(hero(hp=20), LevelPlan(raises={"might": 2}), REG)
    assert new.hp == 30  # max HP rose by 10, still 28 missing


def test_plan_is_empty() -> None:
    assert LevelPlan().is_empty()
    assert not LevelPlan(raises={"might": 1}).is_empty()


def test_spendable_counts_picks_only_when_something_is_learnable() -> None:
    assert spendable(hero(), REG) == 5
    assert spendable(hero(level=1), REG) == 4


def test_auto_build_spends_everything_it_can() -> None:
    built = auto_build(hero(level=3, attribute_points=4, skill_points=4), REG)
    assert (built.attribute_points, built.skill_points, built.ability_picks) == (0, 0, 0)
    assert built.attributes.might == 6
    assert built.attributes.agility == 4
    assert built.skills == {"melee": 4, "lore": 2}
    assert built.abilities == ("bash",)


def test_auto_build_never_raises() -> None:
    sheet = hero(attribute_points=0, skill_points=0, ability_picks=3, level=1)
    assert auto_build(sheet, REG) == sheet


def test_level_plan_rejects_unknown_attributes_and_negative_counts() -> None:
    with pytest.raises(ValueError, match="luck"):
        LevelPlan(raises={"luck": 1})
    with pytest.raises(ValueError):
        LevelPlan(raises={"might": -2})
    with pytest.raises(ValueError):
        LevelPlan(ranks={"melee": -1})
