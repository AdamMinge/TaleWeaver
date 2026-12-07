"""Brain test helpers: plans from dicts, and a ready TurnState (the base test pack, hero
Mira, Wendt and Old Haske)."""

from typing import Any

from builders import game, state, user, version
from pack_builders import BASE_ENTRIES, pack_files
from taleweaver_engine.character import from_archetype
from taleweaver_engine.content import Archetype
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.haggle import Attitude
from taleweaver_engine.packs import load_pack
from taleweaver_engine.registry import Registry
from taleweaver_server.application.brain.state import TurnState
from taleweaver_server.application.games import GameWorld
from taleweaver_server.domain.plan import TurnPlan
from taleweaver_server.domain.world import Entity, EntityKind


def base_registry(entries: str = BASE_ENTRIES) -> Registry:
    return load_pack("base", {"base": pack_files(entries=entries)}).registry


def turn_state(**overrides: object) -> TurnState:
    registry = base_registry()
    g = game(user().id, version())
    hero = from_archetype(registry.get(Archetype, "soldier"), "hero", "Mira")
    haske = from_archetype(registry.get(Archetype, "scout"), "haske", "Old Haske")
    places = {
        "wendt": Entity(
            game_id=g.id,
            id="wendt",
            kind=EntityKind.PLACE,
            name="Wendt",
            summary="a river town",
            created_turn=0,
            updated_turn=0,
        ),
        "haske": Entity(
            game_id=g.id,
            id="haske",
            kind=EntityKind.PERSON,
            name="Old Haske",
            summary="the ferryman",
            attitude=Attitude.NEUTRAL,
            place_id="wendt",
            sheet=haske,
            created_turn=0,
            updated_turn=0,
        ),
    }
    dice = Dice(7)
    fields: dict[str, object] = {
        "game": g,
        "state": state(g.id, dice=dice.snapshot(), location_id="wendt"),
        "registry": registry,
        "party": {"hero": hero},
        "inventory": {"potion": 2},
        "entities": places,
        "dice": dice,
        "number": 1,
    }
    fields.update(overrides)
    return TurnState(**fields)  # type: ignore[arg-type]


def plan(*ops: dict[str, Any], follow_up: bool = False) -> TurnPlan:
    return TurnPlan.model_validate(
        {
            "interpretation": "the player acts",
            "operations": [{"when": {"check": "", "outcomes": []}} | op for op in ops],
            "narration_notes": "keep it short",
            "follow_up": follow_up,
        }
    )


WENDT = {
    "op": "create_entity",
    "id": "wendt",
    "kind": "place",
    "name": "Wendt",
    "summary": "a river town",
    "secret": False,
    "attitude": "none",
    "place": "",
    "template": "",
}
OPENING = [plan(WENDT, {"op": "move_party", "place": "wendt"}), "You arrive in Wendt."]
TALK = {
    "op": "check",
    "label": "talk",
    "who": "hero",
    "attribute": "presence",
    "skill": "",
    "dc": "moderate",
    "reason": "a wary ferryman",
}


def foe(creature: str, name: str = "", boss: bool = False) -> dict[str, Any]:
    return {"creature": creature, "name": name, "boss": boss}


def start_combat(*foes: dict[str, Any], can_flee: bool = True) -> dict[str, Any]:
    return {"op": "start_combat", "foes": list(foes), "can_flee": can_flee, "reason": "ambush"}


def world_of(secret_place: bool = False) -> GameWorld:
    s = turn_state()
    entities = tuple(
        e.model_copy(update={"secret": True}) if e.id == "wendt" and secret_place else e
        for e in s.entities.values()
    )
    return GameWorld(
        game=s.game,
        state=s.state,
        registry=s.registry,
        party=tuple(s.party.values()),
        inventory=s.inventory,
        entities=entities,
    )
