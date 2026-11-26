"""A ready game for brain tests: the base test pack, hero Mira, Wendt and Old Haske."""

from uuid import uuid4

from builders import game, state, user, version
from pack_builders import pack_files
from taleweaver_engine.character import from_archetype
from taleweaver_engine.content import Archetype
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.haggle import Attitude
from taleweaver_engine.packs import load_pack
from taleweaver_engine.registry import Registry
from taleweaver_server.application.brain.state import TurnState
from taleweaver_server.domain.world import Entity, EntityKind


def base_registry() -> Registry:
    return load_pack("base", {"base": pack_files()}).registry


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


__all__ = ["base_registry", "turn_state", "uuid4"]
