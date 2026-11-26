import pytest
from engine_helpers import make_registry
from taleweaver_engine.character import from_archetype, from_creature
from taleweaver_engine.content import Archetype, Attributes, Creature
from taleweaver_engine.encounter import Rating, label_for, rate

HERO = Archetype(id="hero", attributes=Attributes(might=5, agility=3))
RAT = Creature(
    id="rat", level=1, attributes=Attributes(might=0), attack={"source": "pierce", "power": 1}
)
DRAGON = Creature(
    id="dragon",
    level=9,
    attributes=Attributes(might=10, agility=8, spirit=8),
    attack={"source": "slash", "power": 40},
)
REG = make_registry(HERO, RAT, DRAGON)


@pytest.mark.parametrize(
    ("rate_", "label"),
    [
        (1.0, "easy"),
        (0.9, "easy"),
        (0.89, "fair"),
        (0.6, "fair"),
        (0.59, "hard"),
        (0.3, "hard"),
        (0.29, "deadly"),
        (0.0, "deadly"),
    ],
)
def test_label_for_thresholds(rate_: float, label: str) -> None:
    assert label_for(rate_) == label


def test_rating_text() -> None:
    assert str(Rating("fair", 0.72)) == "fair (72% win)"


def test_trivial_is_easy_and_hopeless_is_deadly() -> None:
    party = [from_archetype(HERO, "h", "Hero")]
    assert rate(party, [from_creature(RAT, "rat")], REG, {}, seed=1, runs=10).label == "easy"
    assert (
        rate(party, [from_creature(DRAGON, "dragon")], REG, {}, seed=1, runs=10).label == "deadly"
    )
