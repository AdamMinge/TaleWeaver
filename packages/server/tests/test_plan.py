import json
import typing

from schema_helpers import ALLOWED_KEYS, schema_nodes
from taleweaver_server.application.schema import strict_json_schema
from taleweaver_server.domain.plan import Check, Gate, GiveItem, TurnPlan

OPS = {
    "check",
    "start_combat",
    "open_shop",
    "opposed_check",
    "give_item",
    "take_item",
    "give_coin",
    "take_coin",
    "award_xp",
    "give_reward_item",
    "create_entity",
    "update_entity",
    "change_attitude",
    "reveal",
    "move_party",
    "pass_time",
    "rest",
    "add_companion",
    "remove_companion",
    "teach_ability",
    "answer_fate",
    "quest_step",
    "join_faction",
}


def test_turn_plan_schema_is_strict_and_supported() -> None:
    schema = strict_json_schema(TurnPlan)
    for node in schema_nodes(schema):
        assert set(node) <= ALLOWED_KEYS, node
        assert "discriminator" not in node.get("description", ""), node
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])
    assert "discriminator" not in json.dumps(schema)


def test_every_operation_is_in_the_union() -> None:
    defs = TurnPlan.model_json_schema()["$defs"]
    ops = {d["properties"]["op"]["const"] for d in defs.values() if "op" in d.get("properties", {})}
    assert ops == OPS
    assert typing.get_args(typing.get_args(TurnPlan.model_fields["operations"].annotation)[0])


def test_plan_round_trips_with_gates() -> None:
    plan = TurnPlan(
        interpretation="Mira asks the ferryman.",
        operations=[
            Check(
                op="check",
                label="talk",
                who="hero",
                attribute="presence",
                skill="",
                dc="moderate",
                reason="the ferryman is wary",
                when=Gate(check="", outcomes=[]),
            ),
            GiveItem(
                op="give_item",
                item="potion",
                count=1,
                when=Gate(check="talk", outcomes=["success", "critical"]),
            ),
        ],
        narration_notes="He warms up.",
        follow_up=False,
    )
    assert TurnPlan.model_validate_json(plan.model_dump_json()) == plan


def test_a_decide_request_fits_the_structured_output_limits() -> None:
    from brain_builders import turn_state
    from schema_helpers import (
        MAX_OPTIONAL_PARAMS,
        MAX_UNION_PARAMS,
        optional_params,
        union_params,
    )
    from taleweaver_server.application.brain.lookups import lookup_tools

    async def nothing(query: str) -> list:  # type: ignore[type-arg]
        return []

    tools = lookup_tools(turn_state(), nothing)
    assert [t.name for t in tools] == ["find_content", "look_up_entity", "recall"]
    schemas = [strict_json_schema(TurnPlan)] + [strict_json_schema(t.input_model) for t in tools]
    assert sum(union_params(s) for s in schemas) <= MAX_UNION_PARAMS
    assert sum(optional_params(s) for s in schemas) <= MAX_OPTIONAL_PARAMS


def test_a_fight_turn_reads_as_the_fights_end_not_the_opening() -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from taleweaver_server.domain.plan import TurnRecord

    def turn(kind: str, text: str) -> TurnRecord:
        return TurnRecord(
            game_id=uuid4(),
            number=3,
            kind=kind,  # type: ignore[arg-type]
            player_input=text,
            plans=(),
            results=(),
            narration="",
            created_at=datetime.now(UTC),
        )

    assert turn("fight", "").asked() == "(the fight is over)"
    assert turn("opening", "").asked() == "(the game begins)"
    assert turn("action", "I swim").asked() == "I swim"
