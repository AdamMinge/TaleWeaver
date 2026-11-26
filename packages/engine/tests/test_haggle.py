import pytest
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.checks import Outcome
from taleweaver_engine.content import Attributes, Skill
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.haggle import Attitude, best_haggler, haggle, haggle_bonus

PERSUADE = Skill(id="persuade", attribute="presence")


class Fixed(Dice):
    def __init__(self, value: int) -> None:
        super().__init__(0)
        self.value = value

    def d(self, sides: int, label: str = "") -> int:
        return self.value


def sheet(id: str, presence: int, rank: int = 0) -> CharacterSheet:
    return CharacterSheet(
        id=id, name=id, attributes=Attributes(presence=presence), skills={"persuade": rank}
    )


def test_best_haggler_ties_go_to_first() -> None:
    a, b, c = sheet("a", 2, 1), sheet("b", 3), sheet("c", 1, 2)
    assert haggle_bonus(a, PERSUADE) == 3
    assert best_haggler([a, b, c], PERSUADE) is a
    assert best_haggler([], PERSUADE) is None


@pytest.mark.parametrize(
    ("attitude", "natural", "outcome", "pct"),
    [
        (Attitude.HOSTILE, 15, Outcome.SUCCESS, -10),  # 15 + 5 = 20 vs 20
        (Attitude.HOSTILE, 14, Outcome.PARTIAL, 0),
        (Attitude.FRIENDLY, 13, Outcome.CRITICAL, -20),  # 18 >= 8 + 10
        (Attitude.NEUTRAL, 2, Outcome.FAIL, 10),
    ],
)
def test_haggle_uses_best_talker_and_attitude_dc(
    attitude: Attitude, natural: int, outcome: Outcome, pct: int
) -> None:
    result = haggle([sheet("a", 1), sheet("b", 3, 2)], PERSUADE, attitude, Fixed(natural))
    assert (result.haggler_id, result.check.outcome, result.pct) == ("b", outcome, pct)


def test_haggle_needs_someone() -> None:
    with pytest.raises(ValueError):
        haggle([], PERSUADE, Attitude.NEUTRAL, Dice(1))
