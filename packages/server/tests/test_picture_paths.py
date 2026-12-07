"""Views carry picture paths (under the API root): the client fetches them when the server
makes pictures. A secret place has no picture, just as it has no name."""

from uuid import uuid4

from brain_builders import world_of
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.stats import Attributes
from taleweaver_server.application.fight import FightEnd, fight_loot
from taleweaver_server.application.gear import gear_view
from taleweaver_server.application.levelup import camp_view
from taleweaver_server.application.pictures.paths import (
    combatant_picture,
    game_picture,
    pack_picture,
)
from taleweaver_server.application.trade import Basket, shop_view
from taleweaver_server.application.views import game_summary, party_panel, status_line
from taleweaver_server.domain.world import Entity, EntityKind


def test_paths_are_under_the_api_root() -> None:
    g = uuid4()
    assert game_picture(g, "member", "hero") == f"games/{g}/pictures/member/hero"
    assert pack_picture("base", "archetype", "soldier") == "packs/base/pictures/archetype/soldier"
    assert game_picture(g, "entity", "Not An Id!") == ""  # nothing a key could name


def test_status_line_carries_hero_and_place_pictures() -> None:
    w = world_of()
    line = status_line(w)
    assert line.hero_picture == game_picture(w.game.id, "member", "hero")
    assert line.place_picture == game_picture(w.game.id, "entity", "wendt")


def test_secret_place_has_no_place_picture() -> None:
    assert status_line(world_of(secret_place=True)).place_picture == ""


def test_camp_carries_member_pictures() -> None:
    w = world_of()
    (member,) = camp_view(w).members
    assert member.picture == game_picture(w.game.id, "member", "hero")


def test_gear_carries_item_pictures() -> None:
    w = world_of()
    view = gear_view(w, "hero")
    sword = next(line for line in view.worn if line.item == "sword")
    assert sword.picture == game_picture(w.game.id, "item", "sword")
    assert all(line.picture == "" for line in view.worn if not line.item)
    assert all(line.picture == game_picture(w.game.id, "item", line.item) for line in view.bag)


def test_shop_carries_item_pictures() -> None:
    w = world_of()
    merchant = Entity(
        game_id=w.game.id,
        id="haske",
        kind=EntityKind.PERSON,
        name="Haske",
        summary="a trader",
        shop={"potion": 3},
        created_turn=0,
        updated_turn=0,
    )
    w = w.__class__(**{**w.__dict__, "entities": (*w.entities, merchant)})
    view = shop_view(w, merchant, Basket(buys={}, sells={}, member_id="hero"))
    assert view.wares and all(
        line.picture == game_picture(w.game.id, "item", line.item)
        for line in (*view.wares, *view.bag)
    )


def test_loot_carries_item_pictures() -> None:
    w = world_of()
    end = FightEnd(
        outcome="victory", xp=5, loot=("potion",), coins=3, fallen=(), level_ups=(), game_over=False
    )
    loot = fight_loot(end, w.registry, "crowns", w.game.id)
    assert loot is not None
    assert loot.items[0].picture == game_picture(w.game.id, "item", "potion")


def test_game_summary_carries_the_hero_picture() -> None:
    w = world_of()
    assert game_summary(w.game, w.party[0]).hero_picture == game_picture(
        w.game.id, "member", "hero"
    )


def test_combatants_are_members_creatures_or_people() -> None:
    g = uuid4()
    attrs = Attributes(might=1, agility=1)
    hero = CharacterSheet(id="hero", name="Mira", attributes=attrs)
    wolf = CharacterSheet(id="wolf#1", name="Wolf", attributes=attrs, creature_id="wolf")
    brute = CharacterSheet(id="brute", name="Brute", attributes=attrs)
    assert combatant_picture(g, hero, "party") == game_picture(g, "member", "hero")
    assert combatant_picture(g, wolf, "enemy") == game_picture(g, "creature", "wolf")
    assert combatant_picture(g, brute, "enemy") == game_picture(g, "entity", "brute")


def test_party_panel_has_a_picture_per_member() -> None:
    w = world_of()
    panel = party_panel(w)
    assert panel.pictures == [game_picture(w.game.id, "member", s.id) for s in w.party]
    assert len(panel.pictures) == len(panel.rows)
