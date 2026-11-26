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
