"""Luck: a lucky roll spends a point on two dice, rest brings one back, and fate is the GM's
to grant (spending a point) or refuse (keeping it)."""

from typing import Any

import pytest
from brain_builders import TALK, plan, turn_state
from taleweaver_engine.checks import resolve_check
from taleweaver_engine.dice import Dice
from taleweaver_server.application.brain.resolve import resolve
from taleweaver_server.domain.models import LUCK_MAX


def lucky(luck: int = 2, armed: bool = True) -> Any:
    s = turn_state()
    s.state = s.state.model_copy(update={"luck": luck, "lucky": armed})
    return s


def test_a_lucky_check_rolls_two_dice_spends_a_point_and_disarms() -> None:
    s = lucky()
    r = resolve(plan(TALK), s, 1)
    expected = resolve_check(Dice(7), 1, 0, 12, lucky=True)
    dice = r.lines[0].roll
    assert dice is not None and dice.sides[0].dropped == expected.dropped is not None
    assert dice.sides[0].natural == expected.natural
    assert (s.state.luck, s.state.lucky) == (1, False)
    again = resolve(plan(TALK | {"label": "again"}), s, 2)  # the next roll is a plain one
    assert again.lines[0].roll is not None and again.lines[0].roll.sides[0].dropped is None


def test_no_point_left_means_a_plain_roll() -> None:
    s = lucky(luck=0)
    r = resolve(plan(TALK), s, 1)
    assert r.lines[0].roll is not None and r.lines[0].roll.sides[0].dropped is None
    assert s.state.luck == 0


def test_an_opposed_check_can_be_lucky_too() -> None:
    s = lucky()
    r = resolve(
        plan(
            {
                "op": "opposed_check",
                "label": "grab",
                "who": "hero",
                "attribute": "might",
                "skill": "",
                "against": "haske",
                "their_attribute": "agility",
                "their_skill": "",
                "reason": "a struggle",
            }
        ),
        s,
        1,
    )
    dice = r.lines[0].roll
    assert dice is not None and dice.sides[0].dropped is not None
    assert dice.sides[1].dropped is None and s.state.luck == 1


@pytest.mark.parametrize(("before", "after", "gained"), [(1, 2, True), (LUCK_MAX, LUCK_MAX, False)])
def test_rest_brings_a_point_back(before: int, after: int, gained: bool) -> None:
    s = lucky(luck=before, armed=False)
    r = resolve(plan({"op": "rest", "hours": 8}), s, 1)
    assert s.state.luck == after
    assert ("+1 luck" in [line.text for line in r.lines]) is gained


ANSWER = {"op": "answer_fate", "accepted": True, "reason": ""}


def test_a_granted_fate_spends_a_point() -> None:
    s = lucky(luck=2, armed=False)
    s.fate = "a boat waits under the bridge"
    r = resolve(plan(ANSWER), s, 1)
    assert r.results[0].status == "applied" and "a boat waits" in r.results[0].summary
    assert s.state.luck == 1 and s.fate_answer == "accepted"
    assert [line.text for line in r.lines] == ["✦ Fate granted: -1 luck"]


def test_a_refused_fate_keeps_the_point_and_says_why() -> None:
    s = lucky(luck=2, armed=False)
    s.fate = "the duke owes me a castle"
    r = resolve(plan(ANSWER | {"accepted": False, "reason": "no such debt."}), s, 1)
    assert s.state.luck == 2 and s.fate_answer == "refused"
    assert [(b.kind, b.text) for b in r.lines] == [
        ("system", "Fate refused: no such debt. Your luck is kept.")
    ]


def test_fate_is_answered_only_when_asked_and_only_once() -> None:
    s = lucky(luck=2, armed=False)
    r = resolve(plan(ANSWER), s, 1)
    assert r.results[0].status == "dropped" and "no luck on fate" in r.errors[0]
    s.fate = "a lantern by the door"
    twice = resolve(plan(ANSWER, ANSWER), s, 1)
    assert [x.status for x in twice.results] == ["applied", "dropped"]
    assert s.state.luck == 1
