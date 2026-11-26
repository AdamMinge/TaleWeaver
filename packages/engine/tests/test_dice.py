import json

from taleweaver_engine.dice import Dice


def test_same_seed_same_rolls() -> None:
    a, b = Dice(7), Dice(7)
    assert [a.d(6) for _ in range(20)] == [b.d(6) for _ in range(20)]


def test_snapshot_survives_json_and_continues_the_sequence() -> None:
    d = Dice(42)
    for _ in range(5):
        d.d20()
    snap = json.loads(json.dumps(d.snapshot()))
    expected = [d.d20() for _ in range(10)]
    restored = Dice.restore(snap)
    assert [restored.d20() for _ in range(10)] == expected
    assert restored.history[0].sides == 20


def test_percent_always_rolls_once() -> None:
    d = Dice(1)
    d.percent(0)
    d.percent(100)
    assert [r.sides for r in d.history] == [100, 100]


def test_variance_bounds() -> None:
    d = Dice(3)
    assert all(90 <= d.variance(100) <= 110 for _ in range(200))


def test_history_records_labels() -> None:
    d = Dice(5)
    r = d.d(8, "loot")
    assert (d.history[-1].label, d.history[-1].sides, d.history[-1].result) == ("loot", 8, r)
