import pytest
from engine_helpers import make_registry
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import Ability, Archetype, Attributes, Skill
from taleweaver_engine.progression import (
    ProgressionError,
    add_xp,
    learn_ability,
    learnable,
    spend_attribute_point,
    spend_skill_point,
    xp_to_next,
)


def ability(id: str, level: int = 1) -> Ability:
    return Ability(id=id, level=level, target="self", effects=[{"heal": {"power": 1}}])


ARCH = Archetype(
    id="soldier",
    attributes=Attributes(),
    abilities=["strike"],
    progression={2: ["bash"], 3: ["cry"], 5: ["late"]},
)
REG = make_registry(
    Skill(id="melee", attribute="might"),
    ability("strike"),
    ability("bash", 2),
    ability("cry", 3),
    ability("late", 5),
    ability("taught", 1),
    ARCH,
)


def hero(**update: object) -> CharacterSheet:
    base = CharacterSheet(
        id="h", name="H", attributes=Attributes(), archetype="soldier", abilities=["strike"]
    )
    return base.model_copy(update=update)


def test_add_xp_multi_level() -> None:
    sheet = hero()
    new, gained = add_xp(sheet, 250)
    assert (new.level, new.xp, gained) == (2, 150, 1)
    assert (new.attribute_points, new.skill_points, new.ability_picks) == (2, 2, 1)
    assert (sheet.level, sheet.xp) == (1, 0)
    big, gained = add_xp(sheet, 100 + 200 + 300)
    assert (big.level, big.xp, gained) == (4, 0, 3)
    assert xp_to_next(3) == 300


def test_spend_attribute_point_and_limits() -> None:
    sheet = hero(attribute_points=1)
    new = spend_attribute_point(sheet, "might")
    assert (new.attributes.might, new.attribute_points) == (2, 0)
    assert sheet.attributes.might == 1
    with pytest.raises(ProgressionError, match="no attribute points left"):
        spend_attribute_point(new, "might")
    capped = hero(attribute_points=1, attributes=Attributes(wits=10))
    with pytest.raises(ProgressionError, match="wits is already at 10"):
        spend_attribute_point(capped, "wits")


def test_spend_skill_point_and_limits() -> None:
    new = spend_skill_point(hero(skill_points=1), "melee", REG)
    assert (new.skills, new.skill_points) == ({"melee": 1}, 0)
    with pytest.raises(ProgressionError, match="unknown skill: 'lore'"):
        spend_skill_point(hero(skill_points=1), "lore", REG)
    with pytest.raises(ProgressionError, match="melee is already at rank 5"):
        spend_skill_point(hero(skill_points=1, skills={"melee": 5}), "melee", REG)


def test_learnable_order_and_filters() -> None:
    sheet = hero(level=3, known_abilities=["strike", "taught", "missing"])
    assert learnable(sheet, REG) == ["bash", "cry", "taught"]


def test_learn_ability_errors() -> None:
    sheet = hero(level=2, ability_picks=1)
    learned = learn_ability(sheet, "bash", REG)
    assert (learned.abilities, learned.ability_picks) == (("strike", "bash"), 0)
    with pytest.raises(ProgressionError, match="no ability picks left"):
        learn_ability(learned, "cry", REG)
    with pytest.raises(ProgressionError, match="'strike' is already learned"):
        learn_ability(sheet, "strike", REG)
    with pytest.raises(ProgressionError, match="'cry' requires a higher level"):
        learn_ability(sheet, "cry", REG)
    with pytest.raises(ProgressionError, match="'ghost' is not a known ability"):
        learn_ability(sheet, "ghost", REG)


def test_unknown_attribute_is_a_progression_error() -> None:
    with pytest.raises(ProgressionError, match="unknown attribute: 'luck'"):
        spend_attribute_point(hero(attribute_points=1), "luck")


def test_returned_sheets_and_content_have_no_mutable_lists() -> None:
    sheet = hero(level=2, ability_picks=1)
    learned = learn_ability(sheet, "bash", REG)
    with pytest.raises(AttributeError):
        learned.abilities.append("hack")  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        REG.get(Archetype, "soldier").abilities.append("hack")  # type: ignore[attr-defined]
    assert sheet.abilities == ("strike",)
