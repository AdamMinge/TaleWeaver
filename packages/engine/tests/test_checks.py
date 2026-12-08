import pytest
from taleweaver_engine.checks import (
    DCTier,
    Outcome,
    classify,
    resolve_check,
    resolve_opposed,
)
from taleweaver_engine.dice import Dice


class Fixed(Dice):
    def __init__(self, value: int) -> None:
        super().__init__(0)
        self.value = value

    def d(self, sides: int, label: str = "") -> int:
        return self.value


@pytest.mark.parametrize(
    ("nat", "total", "dc", "out"),
    [
        (1, 40, 12, "fail"),
        (20, 5, 12, "critical"),
        (10, 22, 12, "critical"),
        (10, 12, 12, "success"),
        (10, 9, 12, "partial"),
        (10, 8, 12, "fail"),
    ],
)
def test_classify(nat: int, total: int, dc: int, out: str) -> None:
    assert classify(nat, total, dc) == Outcome(out)


def test_resolve_check_adds_attribute_and_rank() -> None:
    r = resolve_check(Fixed(10), attribute=3, skill_rank=2, dc=DCTier.MODERATE)
    assert (r.natural, r.total, r.dc, r.outcome) == (10, 15, 12, Outcome.SUCCESS)


def test_opposed_tie_goes_to_defender() -> None:
    assert resolve_opposed(Fixed(10), (2, 1), (2, 1)).attacker_wins is False


def test_dc_tiers() -> None:
    assert [t.value for t in DCTier] == [8, 12, 16, 20, 24]


class Faces(Dice):
    """Dice that give these faces in turn."""

    def __init__(self, *faces: int) -> None:
        super().__init__(0)
        self.faces = list(faces)

    def d(self, sides: int, label: str = "") -> int:
        return self.faces.pop(0)


def test_a_lucky_check_rolls_two_dice_and_keeps_the_better() -> None:
    r = resolve_check(Faces(4, 15), attribute=1, skill_rank=0, dc=12, lucky=True)
    assert (r.natural, r.dropped, r.total, r.outcome) == (15, 4, 16, Outcome.SUCCESS)
    plain = resolve_check(Faces(4, 15), attribute=1, skill_rank=0, dc=12)
    assert (plain.natural, plain.dropped) == (4, None)


def test_an_opposed_roll_tells_both_dice_and_luck_helps_the_attacker() -> None:
    r = resolve_opposed(Faces(3, 17, 9), (2, 1), (1, 0), lucky=True)
    assert (r.attacker_natural, r.attacker_dropped, r.defender_natural) == (17, 3, 9)
    assert (r.attacker_total, r.defender_total, r.attacker_wins) == (20, 10, True)
