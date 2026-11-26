from combat_helpers import fighter
from engine_helpers import make_registry
from taleweaver_engine.content import Archetype, Attributes, Creature
from taleweaver_engine.sim import simulate

REG = make_registry(
    Archetype(id="hero", attributes=Attributes(might=5, agility=3)),
    Creature(
        id="rat", level=1, attributes=Attributes(might=0), attack={"source": "pierce", "power": 1}
    ),
    Creature(
        id="dragon",
        level=9,
        attributes=Attributes(might=10, agility=8, spirit=8),
        attack={"source": "slash", "power": 40},
    ),
)


def test_counts_add_up_and_are_deterministic() -> None:
    report = simulate(REG, ["hero"], ["rat", "rat"], runs=20, seed=7)
    assert report.victories + report.defeats + report.fled + report.timeouts == 20
    assert report == simulate(REG, ["hero"], ["rat", "rat"], runs=20, seed=7)
    assert report.victory_rate == report.victories / 20


def test_trivial_and_hopeless() -> None:
    assert simulate(REG, ["hero"], ["rat"], runs=10, seed=1).victory_rate == 1.0
    assert simulate(REG, ["hero"], ["dragon"], runs=10, seed=1).victories == 0


def test_fighter_helper_is_shared() -> None:
    assert fighter("x").name == "X"
