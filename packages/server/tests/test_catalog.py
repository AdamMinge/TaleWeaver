"""The command catalogue: every command the player may use, and what fits its argument."""

from dataclasses import replace

from brain_builders import turn_state
from builders import fixed_live, user
from fakes import memory_uow_factory
from taleweaver_engine.character import from_archetype
from taleweaver_engine.content import Archetype
from taleweaver_protocol import CommandCatalog
from taleweaver_server.application.catalog_commands import command_catalog
from taleweaver_server.application.commands import CommandRegistry, default_commands
from taleweaver_server.application.games import GameWorld
from taleweaver_server.application.metering import CostReport
from taleweaver_server.domain.models import UserRole
from taleweaver_server.domain.world import Entity, EntityKind


def world(**more: object) -> GameWorld:
    s = turn_state()
    odo = from_archetype(s.registry.get(Archetype, "scout"), "odo", "Odo")
    entities = list(s.entities.values())
    entities.append(
        Entity(
            game_id=s.game.id,
            id="smuggler",
            kind=EntityKind.PERSON,
            name="The Smuggler",
            summary="",
            secret=True,
            place_id="wendt",
            shop={"potion": 3},
            created_turn=0,
            updated_turn=0,
        )
    )
    entities = [
        e.model_copy(update={"shop": {"potion": 2}}) if e.id == "haske" else e for e in entities
    ]
    w = GameWorld(
        game=s.game,
        state=s.state,
        registry=s.registry,
        party=(*s.party.values(), odo),
        inventory=s.inventory,
        entities=tuple(entities),
    )
    return replace(w, **more)  # type: ignore[arg-type]


def catalog(role: UserRole = UserRole.PLAYER) -> CommandCatalog:
    factory = memory_uow_factory()
    registry = CommandRegistry(
        default_commands(CostReport(factory, lambda: None, fixed_live())),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        factory,
        lambda: None,  # type: ignore[arg-type,return-value]
    )
    return command_catalog(world(), user("mira", role=role), registry)


def entry(c: CommandCatalog, name: str):  # type: ignore[no-untyped-def]
    return next(e for e in c.commands if e.name == name)


def values(c: CommandCatalog, name: str) -> list[str]:
    return [choice.value for choice in entry(c, name).choices]


def test_member_commands_list_the_living_party() -> None:
    c = catalog()
    assert c.members == ["Mira", "Odo"]
    for name in ("sheet", "stats", "skills", "abilities", "worn", "gear", "levelup"):
        assert values(c, name) == ["Mira", "Odo"], name
    assert entry(c, "sheet").choices[1].note == "L1"


def test_spend_commands_list_what_can_be_raised_trained_or_learned() -> None:
    c = catalog()
    assert "Might" in values(c, "raise") and entry(c, "raise").on_who
    assert "Melee" in values(c, "train") and entry(c, "train").on_who
    assert entry(c, "learn").on_who
    melee = next(ch for ch in entry(c, "train").choices if ch.value == "Melee")
    assert melee.note == "rank 2"


def test_shop_lists_merchants_present_and_never_a_secret_one() -> None:
    assert values(catalog(), "shop") == ["Old Haske"]


def test_codex_and_look_never_list_secrets() -> None:
    c = catalog()
    for name in ("codex", "look"):
        assert "Wendt" in values(c, name) and "Old Haske" in values(c, name)
        assert "The Smuggler" not in values(c, name)


def test_free_text_commands_have_no_choices_and_help_is_listed() -> None:
    c = catalog()
    for name in ("note", "recall", "find"):
        assert values(c, name) == []
    assert {"help", "retry", "inventory"} <= {e.name for e in c.commands}
    assert all(e.aliases == [] for e in c.commands)  # one name per command


def test_admin_only_commands_only_for_admins() -> None:
    assert "debug" not in {e.name for e in catalog().commands}
    assert "debug" in {e.name for e in catalog(UserRole.ADMIN).commands}
