import json
import typing

from schema_helpers import ALLOWED_KEYS, schema_nodes
from taleweaver_server.application.schema import strict_json_schema
from taleweaver_server.domain.plan import Check, Gate, GiveItem, TurnPlan

OPS = {
    "check",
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
                skill=None,
                dc="moderate",
                reason="the ferryman is wary",
                when=None,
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
