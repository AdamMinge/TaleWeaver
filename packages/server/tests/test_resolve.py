import re
from typing import Any

from brain_builders import base_registry, foe, start_combat, turn_state
from pack_builders import FIGHT_ENTRIES
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.checks import Outcome, resolve_check
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.rewards import RewardTier, coin_amount
from taleweaver_engine.stats import Attributes
from taleweaver_server.application.brain.resolve import resolve
from taleweaver_server.application.brain.state import TurnState
from taleweaver_server.domain.models import GameClock
from taleweaver_server.domain.plan import TurnPlan


def plan(*ops: dict[str, Any]) -> TurnPlan:
    return TurnPlan.model_validate(
        {
            "interpretation": "test",
            "operations": [{"when": {"check": "", "outcomes": []}} | op for op in ops],
            "narration_notes": "",
            "follow_up": False,
        }
    )


TALK = {
    "op": "check",
    "label": "talk",
    "who": "hero",
    "attribute": "presence",
    "skill": "",
    "dc": "moderate",
    "reason": "wary ferryman",
}


def seeded_talk() -> Outcome:
    return resolve_check(Dice(7), 1, 0, 12).outcome


def test_check_rolls_with_seeded_dice_and_records_outcome() -> None:
    s = turn_state()
    r = resolve(plan(TALK), s, 1)
    (result,) = r.results
    assert result.status == "applied" and result.outcome == seeded_talk()
    assert r.outcomes["talk"] == seeded_talk()
    assert [line.kind for line in r.lines] == ["roll"]
    assert r.lines[0].text.startswith("Mira — Presence ")


def test_a_rolls_line_carries_its_dice() -> None:
    seeded = resolve_check(Dice(7), 1, 0, 12)
    r = resolve(plan(TALK), turn_state(), 1)
    dice = r.lines[0].roll
    assert dice is not None
    (side,) = dice.sides
    assert (side.name, side.natural, side.dropped, side.total) == (
        "Mira",
        seeded.natural,
        None,
        seeded.total,
    )
    assert side.bonuses == [("Presence", 1)]
    assert (dice.dc, dice.outcome, dice.reason) == (12, str(seeded.outcome), "wary ferryman")


def test_gate_applies_skips_and_rejects() -> None:
    seeded = seeded_talk()
    other = [o for o in Outcome if o != seeded]
    give = {"op": "give_item", "item": "potion", "count": 1}
    s = turn_state()
    r = resolve(
        plan(
            TALK,
            give | {"when": {"check": "talk", "outcomes": [seeded]}},
            give | {"when": {"check": "talk", "outcomes": other}},
            give | {"when": {"check": "nope", "outcomes": [seeded]}},
        ),
        s,
        1,
    )
    assert [x.status for x in r.results] == ["applied", "applied", "skipped", "dropped"]
    assert r.errors == ("op 3 (give_item): gate on unknown check 'nope'",)
    assert s.inventory == {"potion": 3}


def test_duplicate_check_labels_are_dropped() -> None:
    r = resolve(plan(TALK, TALK), turn_state(), 1)
    assert r.errors == ("op 1 (check): duplicate check label 'talk'",)


def test_rejected_op_changes_nothing() -> None:
    s = turn_state()
    r = resolve(plan({"op": "take_item", "item": "potion", "count": 3}), s, 1)
    assert r.errors == ("op 0 (take_item): the party has only 2 potion",)
    assert s.inventory == {"potion": 2} and r.lines == ()


def test_coin_and_xp_come_from_tiers() -> None:
    s = turn_state()
    expected = coin_amount(RewardTier.FAIR, 1, Dice(7), s.game.rewards)
    r = resolve(
        plan(
            {"op": "give_coin", "size": "fair", "reason": "a tip"},
            {"op": "take_coin", "size": "hoard", "reason": "a bribe"},
            {"op": "award_xp", "size": "large", "reason": "a good deed"},
        ),
        s,
        1,
    )
    assert s.state.coins == 50 + expected
    assert [x.status for x in r.results] == ["applied", "dropped", "applied"]
    assert "the party can't pay" in r.errors[0]
    assert s.party["hero"].xp == 80
    assert [line.text for line in r.lines] == [f"+{expected} crowns", "+80 XP"]


def test_entities_create_update_move_and_secret_lines() -> None:
    s = turn_state()
    r = resolve(
        plan(
            {
                "op": "create_entity",
                "id": "marsh-road",
                "kind": "place",
                "name": "The Marsh Road",
                "summary": "a drowned track",
                "secret": False,
                "attitude": "none",
                "place": "",
                "template": "",
            },
            {"op": "move_party", "place": "marsh-road"},
            {
                "op": "create_entity",
                "id": "lost-wagons",
                "kind": "quest",
                "name": "The Lost Wagons",
                "summary": "find the caravan",
                "secret": True,
                "attitude": "none",
                "place": "",
                "template": "",
            },
            {
                "op": "create_entity",
                "id": "haske",
                "kind": "person",
                "name": "Another Haske",
                "summary": "",
                "secret": False,
                "attitude": "none",
                "place": "",
                "template": "",
            },
        ),
        s,
        1,
    )
    assert s.state.location_id == "marsh-road"
    assert r.errors == ("op 3 (create_entity): id 'haske' is taken",)
    assert [line.text for line in r.lines] == ["Now at: The Marsh Road"]  # the secret is silent
    assert s.entities["lost-wagons"].secret and s.entities["lost-wagons"].created_turn == 1
    revealed = resolve(plan({"op": "reveal", "id": "lost-wagons"}), s, 1)
    assert [line.text for line in revealed.lines] == ["New quest: The Lost Wagons"]
    assert not s.entities["lost-wagons"].secret


def companion(id: str) -> CharacterSheet:
    return CharacterSheet(id=id, name=id.title(), attributes=Attributes())


def test_companions_and_party_limit() -> None:
    s = turn_state()
    r = resolve(plan({"op": "add_companion", "id": "haske"}), s, 1)
    assert list(s.party) == ["hero", "haske"] and r.lines[0].text == "Old Haske joins the party"
    s.party.update({"a": companion("a"), "b": companion("b")})
    full = turn_state(party=dict(s.party), entities=dict(s.entities))
    full.entities["haske2"] = s.entities["haske"].model_copy(
        update={"id": "haske2", "sheet": companion("haske2")}
    )
    r = resolve(
        plan(
            {"op": "add_companion", "id": "haske2"},
            {"op": "remove_companion", "id": "hero"},
        ),
        full,
        1,
    )
    assert r.errors == (
        "op 0 (add_companion): the party is full (4)",
        "op 1 (remove_companion): the hero can't leave the party",
    )


def test_rest_restores_and_passes_time() -> None:
    s = turn_state()
    s.party["hero"] = s.party["hero"].model_copy(update={"hp": 3})
    r = resolve(plan({"op": "rest", "hours": 8}), s, 1)
    assert s.party["hero"].hp is None and s.state.clock == GameClock(day=1, hour=16)
    assert [line.text for line in r.lines] == ["The party rests and recovers."]
    resolve(plan({"op": "pass_time", "hours": 20}), s, 1)
    assert s.state.clock == GameClock(day=2, hour=12)
    bad = resolve(plan({"op": "pass_time", "hours": 0}), s, 1)
    assert bad.results[0].status == "dropped"


def test_copy_isolates_and_replays_dice() -> None:
    s = turn_state()
    first, second = s.copy(), s.copy()
    a = resolve(plan(TALK), first, 1)
    b = resolve(plan(TALK), second, 1)
    assert a.lines == b.lines
    assert s.inventory == {"potion": 2} and s.dice.snapshot() == Dice(7).snapshot()


def test_changes_reports_only_differences() -> None:
    original = turn_state()
    work = original.copy()
    resolve(
        plan(
            {"op": "give_item", "item": "potion", "count": 1},
            {"op": "move_party", "place": "wendt"},
        ),
        work,
        1,
    )
    changes = work.changes(original)
    assert changes.inventory == {"potion": 1} and changes.entities == []
    assert changes.state.location_id == "wendt" and changes.state.turn == 1
    assert changes.sheets == [] and changes.joined == [] and changes.left == []


def test_an_opposed_check_reveals_a_secret_opponent() -> None:
    s = turn_state()
    s.entities["haske"] = s.entities["haske"].model_copy(update={"secret": True})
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
    assert "Old Haske" in r.lines[0].text  # named on the roll line, so no longer a secret
    assert not s.entities["haske"].secret
    dice = r.lines[0].roll
    assert dice is not None and dice.dc is None
    assert [side.name for side in dice.sides] == ["Mira", "Old Haske"]
    assert [side.bonuses[0][0] for side in dice.sides] == ["Might", "Agility"]
    assert dice.outcome.endswith(" wins")


def test_a_gate_on_a_skipped_check_is_skipped_not_dropped() -> None:
    seeded = seeded_talk()
    other = [o for o in Outcome if o != seeded]
    haggle = TALK | {"label": "haggle", "when": {"check": "talk", "outcomes": other}}
    give = {
        "op": "give_item",
        "item": "potion",
        "count": 1,
        "when": {"check": "haggle", "outcomes": list(Outcome)},
    }
    r = resolve(plan(TALK, haggle, give), turn_state(), 1)
    assert [x.status for x in r.results] == ["applied", "skipped", "skipped"]
    assert r.errors == ()  # nothing to repair: the plan was fine
    assert "haggle" in r.results[2].summary


def test_secret_creations_are_marked_for_the_narrator_like_the_context() -> None:
    r = resolve(
        plan(
            {
                "op": "create_entity",
                "id": "vex",
                "kind": "person",
                "name": "Vex",
                "summary": "a fence",
                "secret": True,
                "attitude": "none",
                "place": "",
                "template": "",
            }
        ),
        turn_state(),
        1,
    )
    assert "[secret]" in r.results[0].summary and "(secret)" not in r.results[0].summary


def test_roll_lines_carry_their_tone() -> None:
    from taleweaver_server.application.brain.resolve import TONE_BY_OUTCOME

    r = resolve(plan(TALK, {"op": "give_item", "item": "potion", "count": 1}), turn_state(), 1)
    roll, change = r.lines
    assert roll.tone == TONE_BY_OUTCOME[seeded_talk()] and change.tone is None
    assert TONE_BY_OUTCOME == {
        Outcome.CRITICAL: "good",
        Outcome.SUCCESS: "good",
        Outcome.PARTIAL: "mixed",
        Outcome.FAIL: "bad",
    }


def fight_state(**overrides: object) -> TurnState:
    return turn_state(registry=base_registry(FIGHT_ENTRIES), **overrides)


def test_start_combat_validates_and_rates() -> None:
    state = fight_state()
    r = resolve(plan(start_combat(foe("wolf"), foe("wolf", "Grey Fang", boss=True))), state, 1)
    assert r.errors == () and state.fight is not None
    fight = state.fight
    assert [s.name for s in fight.foes] == ["Wolf", "Grey Fang"] and fight.bosses == {"wolf#2"}
    assert fight.can_flee and fight.started_turn == 1 and fight.moves == ()
    assert re.fullmatch(r"(easy|fair|hard|deadly) \(\d+% win\)", fight.rating)
    assert r.results[0].summary.startswith(f"a {fight.rating.split()[0]} fight begins: ")
    assert [line.text for line in r.lines] == ["A fight begins!"]

    unknown = fight_state()
    r = resolve(plan(start_combat(foe("dragon"))), unknown, 1)
    assert "unknown creature 'dragon'" in r.errors[0] and unknown.fight is None

    twice = fight_state()
    r = resolve(plan(start_combat(foe("wolf")), start_combat(foe("wolf"))), twice, 1)
    assert [x.status for x in r.results] == ["applied", "dropped"] and "one fight" in r.errors[0]

    for count in (0, 7):
        crowd = fight_state()
        r = resolve(plan(start_combat(*[foe("wolf")] * count)), crowd, 1)
        assert "1 to 6 foes" in r.errors[0] and crowd.fight is None


def test_no_fight_starts_with_the_party_down_or_a_fight_pending() -> None:
    down = fight_state()
    down.party = {id: s.model_copy(update={"hp": 0}) for id, s in down.party.items()}
    r = resolve(plan(start_combat(foe("wolf"))), down, 1)
    assert "no one in the party can fight" in r.errors[0] and down.fight is None

    busy = fight_state()
    busy.state = busy.state.model_copy(update={"pending_fight": {"anything": 1}})
    r = resolve(plan(start_combat(foe("wolf"))), busy, 1)
    assert "already" in r.errors[0] and busy.fight is None


def test_a_dropped_start_rolls_no_dice_and_copies_carry_the_fight() -> None:
    state = fight_state()
    before = state.dice.snapshot()
    resolve(plan(start_combat(foe("dragon"))), state, 1)
    assert state.dice.snapshot() == before
    resolve(plan(start_combat(foe("wolf"))), state, 1)
    assert state.copy().fight == state.fight is not None


def test_no_fight_in_the_opening() -> None:
    state = fight_state(number=0)
    r = resolve(plan(start_combat(foe("wolf"))), state, 1)
    assert "no fight in the opening scene" in r.errors[0] and state.fight is None


def shop_op(merchant: str = "haske", *stock: tuple[str, int]) -> dict[str, object]:
    lines = [{"item": i, "count": n} for i, n in stock]
    return {"op": "open_shop", "merchant": merchant, "stock": lines, "reason": "market day"}


def test_open_shop_sets_stock_and_says_so() -> None:
    state = fight_state()
    r = resolve(plan(shop_op("haske", ("potion", 3), ("sword", 1))), state, 1)
    assert r.errors == ()
    assert state.entities["haske"].shop == {"potion": 3, "sword": 1}
    assert [line.text for line in r.lines] == ["Old Haske will trade — /shop"]
    assert "Potion" in r.results[0].summary and "8" in r.results[0].summary
    empty = fight_state()
    r = resolve(plan(shop_op("haske")), empty, 1)
    assert r.errors == () and empty.entities["haske"].shop == {}


def test_open_shop_refusals() -> None:
    from taleweaver_server.domain.world import EntityStatus

    cases = [
        (shop_op("nobody", ("potion", 1)), "no entity 'nobody'"),
        (shop_op("wendt", ("potion", 1)), "'wendt' isn't a person"),
        (shop_op("haske", ("dragon-egg", 1)), "unknown item 'dragon-egg'"),
        (shop_op("haske", ("pebble", 1)), "Pebble has no price"),
        (shop_op("haske", ("potion", 0)), "count must be 1 to 20"),
        (shop_op("haske", ("potion", 21)), "count must be 1 to 20"),
        (shop_op("haske", *[("potion", 1)] * 13), "at most 12 wares"),
        (shop_op("haske", ("potion", 1), ("potion", 2)), "Potion is listed twice"),
    ]
    for op, reason in cases:
        state = fight_state()
        r = resolve(plan(op), state, 1)
        assert reason in r.errors[0], (reason, r.errors)
        assert state.entities["haske"].shop is None
    gone = fight_state()
    gone.entities["haske"] = gone.entities["haske"].model_copy(update={"status": EntityStatus.GONE})
    r = resolve(plan(shop_op("haske", ("potion", 1))), gone, 1)
    assert "Old Haske is gone" in r.errors[0]


def test_a_secret_merchant_gets_no_line() -> None:
    state = fight_state()
    state.entities["haske"] = state.entities["haske"].model_copy(update={"secret": True})
    r = resolve(plan(shop_op("haske", ("potion", 1))), state, 1)
    assert r.errors == () and r.lines == ()


def test_a_lead_gets_a_line_when_found_and_when_followed() -> None:
    s = turn_state()
    found = resolve(
        plan(
            {
                "op": "create_entity",
                "id": "ferry-rumour",
                "kind": "thread",
                "name": "The ferryman's rumour",
                "summary": "he saw the wagons",
                "secret": False,
                "attitude": "none",
                "place": "",
                "template": "",
            }
        ),
        s,
        1,
    )
    assert [line.text for line in found.lines] == ["Lead: The ferryman's rumour"]
    followed = resolve(
        plan(
            {
                "op": "update_entity",
                "id": "ferry-rumour",
                "summary": "",
                "status": "resolved",
                "place": "",
            }
        ),
        s,
        2,
    )
    assert [line.text for line in followed.lines] == ["Lead followed: The ferryman's rumour"]


def test_every_op_has_a_resolver() -> None:
    import typing

    from taleweaver_server.application.brain.resolve import registered
    from taleweaver_server.domain.plan import Operation

    ops = set(typing.get_args(typing.get_args(Operation)[0]))
    assert ops and ops <= registered()
