from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import BaseModel, ValidationError
from taleweaver_protocol import (
    Action,
    CampMember,
    CampView,
    Command,
    ErrorMessage,
    FightChoice,
    FightCombatant,
    FightView,
    GameSummary,
    GearIntent,
    GearLine,
    GearView,
    Hello,
    LevelRow,
    LevelUpIntent,
    LevelUpView,
    LoginRequest,
    LootItem,
    LootView,
    NarrationChunk,
    Notice,
    Panel,
    ScreenIntent,
    ScreenState,
    ShopIntent,
    ShopLine,
    ShopView,
    StatusLine,
    StoryBlock,
    TurnDone,
    Welcome,
    WornLine,
    parse_client_message,
    parse_server_message,
)

SUMMARY = GameSummary(
    id=uuid4(),
    title="Drowned Road",
    pack_id="warhammer_fantasy",
    hero_name="Mira",
    hero_level=1,
    last_played_at=datetime(2026, 11, 26, tzinfo=UTC),
    status="active",
)


@pytest.mark.parametrize(
    "message",
    [
        Hello(protocol_version="1.0"),
        Action(text="look around"),
        Command(name="party", args=["mira"]),
        ScreenIntent(screen="fight", choice=2, step=5),
    ],
)
def test_client_messages_round_trip_by_type(message: BaseModel) -> None:
    assert parse_client_message(message.model_dump_json()) == message


@pytest.mark.parametrize(
    "message",
    [
        Welcome(game=SUMMARY, currency="gold crowns"),
        StoryBlock(seq=None, kind="system", text="Hi"),
        StoryBlock(seq=4, kind="dialogue", text="Fools.", speaker="Old Haske"),
        TurnDone(suggestions=["Take the marsh road"]),
        Panel(panel="party", title="Party", rows=[("Mira L1", "HP 44/44")]),
        Notice(text="Opened elsewhere."),
        NarrationChunk(text="Rain"),
        ScreenState(
            screen="fight",
            view=FightView(
                actor="Mira",
                combatants=[
                    FightCombatant(
                        id="hero",
                        name="Mira",
                        side="party",
                        hp=40,
                        max_hp=44,
                        mp=11,
                        max_mp=11,
                        alive=True,
                        boss=False,
                        statuses=["Guard"],
                    ),
                    FightCombatant(
                        id="wolf#1",
                        name="Wolf",
                        side="enemy",
                        hp=0,
                        max_hp=20,
                        mp=0,
                        max_mp=0,
                        alive=False,
                        boss=True,
                        statuses=[],
                    ),
                ],
                step=5,
                next_up=["Mira", "Wolf"],
                choices=[
                    FightChoice(index=0, label="Attack Wolf"),
                    FightChoice(index=1, label="Defend"),
                ],
                log=["Mira hits Wolf for 6."],
                outcome="",
                rating="fair (64% win)",
            ),
        ),
        StoryBlock(seq=5, kind="roll", text="Mira — Presence 14 vs 12: success", tone="good"),
        StatusLine(
            hero="Mira",
            level=1,
            hp=40,
            max_hp=44,
            mp=11,
            max_mp=11,
            coins=50,
            currency="gold",
            day=1,
            hour=8,
            place="Wendt",
        ),
        ErrorMessage(code="bad_message", message="?"),
    ],
)
def test_server_messages_round_trip_by_type(message: BaseModel) -> None:
    assert parse_server_message(message.model_dump_json()) == message


@pytest.mark.parametrize("raw", ['{"type": "shout", "text": "x"}', "not json", "{}"])
def test_unknown_types_are_rejected(raw: str) -> None:
    with pytest.raises(ValidationError):
        parse_client_message(raw)


def test_unknown_fields_are_ignored_for_forward_compatibility() -> None:
    assert parse_client_message('{"type": "action", "text": "x", "mood": "bold"}') == Action(
        text="x"
    )
    parsed = parse_server_message('{"type": "notice", "text": "hi", "priority": 2}')
    assert parsed == Notice(text="hi")


def test_login_fields_are_bounded() -> None:
    with pytest.raises(ValidationError):
        LoginRequest(username="x" * 65, password="p")
    with pytest.raises(ValidationError):
        LoginRequest(username="mira", password="p" * 201)


def test_action_text_is_stripped_and_bounded() -> None:
    assert Action(text="  hi  ").text == "hi"
    with pytest.raises(ValidationError):
        Action(text="   ")
    with pytest.raises(ValidationError):
        Action(text="x" * 2001)


def test_panel_rows_survive_json() -> None:
    panel = Panel(panel="inventory", title="Bag", rows=[("Potion", "2"), ("Purse", "50 gold")])
    parsed = parse_server_message(panel.model_dump_json())
    assert isinstance(parsed, Panel)
    assert parsed.rows == [("Potion", "2"), ("Purse", "50 gold")]


def test_an_intent_names_the_step_it_answers() -> None:
    raw = '{"type": "intent", "screen": "fight", "choice": 1, "step": 3}'
    intent = parse_client_message(raw)
    assert isinstance(intent, ScreenIntent) and intent.step == 3


def _loot() -> LootView:
    return LootView(
        items=[LootItem(name="Potion", count=2, rows=[("Use", "heal 10")])],
        coins=5,
        currency="gold",
    )


def test_a_loot_screen_round_trips() -> None:
    message = ScreenState(screen="loot", view=_loot())
    assert parse_server_message(message.model_dump_json()) == message


def test_a_screen_must_match_its_view() -> None:
    with pytest.raises(ValidationError):
        ScreenState(screen="fight", view=_loot())


def test_a_1_3_fight_screen_still_parses() -> None:
    raw = (
        '{"type": "screen", "screen": "fight", "view": {"actor": "Mira", "combatants": [], '
        '"next_up": [], "choices": [{"index": 0, "label": "Defend"}], "log": [], '
        '"outcome": "", "rating": "easy", "step": 0}}'
    )
    message = parse_server_message(raw)
    assert isinstance(message, ScreenState) and message.view.kind == "fight"
    choice = message.view.choices[0]  # type: ignore[union-attr]
    assert (choice.group, choice.detail) == ("actions", "")
    assert message.view.turn_order == [] and message.view.taunt == ""  # type: ignore[union-attr]


def test_a_shop_intent_round_trips() -> None:
    intent = ShopIntent(merchant="oda", action="pay", buys={"potion": 2}, sells={"axe": 1})
    assert parse_client_message(intent.model_dump_json()) == intent
    plain = parse_client_message('{"type": "shop", "merchant": "oda", "action": "look"}')
    assert isinstance(plain, ShopIntent) and plain.buys == {} and plain.member == ""


def test_a_shop_screen_round_trips() -> None:
    line = ShopLine(
        item="potion", name="Potion", price=8, count=1, basket=2, about=[("Price", "8")]
    )
    view = ShopView(
        merchant="oda",
        merchant_name="Oda",
        attitude="neutral",
        haggle="",
        can_haggle=True,
        member="hero",
        members=[("hero", "Mira")],
        wares=[line],
        bag=[],
        buys={"potion": 2},
        sells={},
        total=16,
        coins=50,
        currency="gold",
        problem="",
        done="",
    )
    message = ScreenState(screen="shop", view=view)
    assert parse_server_message(message.model_dump_json()) == message


def test_a_gear_intent_and_screen_round_trip() -> None:
    intent = GearIntent(member="hero", action="wear", item="axe")
    assert parse_client_message(intent.model_dump_json()) == intent
    view = GearView(
        member="hero",
        members=[("hero", "Mira")],
        worn=[
            WornLine(
                slot="main_hand",
                label="Main hand",
                item="sword",
                name="Sword",
                about=[],
                compare=[],
            )
        ],
        bag=[
            GearLine(
                item="potion", name="Potion", count=2, action="drink", note="", about=[], compare=[]
            )
        ],
        stats=[("Attack", "slash 4")],
        hp="44/44",
        mp="11/11",
        done="",
    )
    message = ScreenState(screen="gear", view=view)
    assert parse_server_message(message.model_dump_json()) == message


def test_level_up_and_camp_round_trip() -> None:
    intent = LevelUpIntent(member="hero", action="save", raises={"might": 1}, learn=["cleave"])
    assert parse_client_message(intent.model_dump_json()) == intent
    row = LevelRow(id="might", name="Might", value=4, staged=1, can_add=True, note="")
    view = LevelUpView(
        member="hero",
        members=[("hero", "Mira")],
        level=2,
        xp="10/200",
        attribute_points=1,
        skill_points=2,
        ability_picks=1,
        attributes=[row],
        skills=[],
        abilities=[],
        raises={"might": 1},
        ranks={},
        learn=[],
        preview=[("Might", "4 -> 5")],
        problem="",
        done="",
    )
    camp = CampView(
        members=[
            CampMember(
                id="hero",
                name="Mira",
                level=2,
                hp="44/44",
                mp="11/11",
                xp="10/200",
                points=4,
                down=False,
            )
        ],
        when="Day 1, 08:00",
        place="Wendt",
        usable=["Potion"],
    )
    for message in (
        ScreenState(screen="levelup", view=view),
        ScreenState(screen="camp", view=camp),
    ):
        assert parse_server_message(message.model_dump_json()) == message


def test_catalog_round_trips() -> None:
    from taleweaver_protocol import ArgChoice, CatalogEntry, CommandCatalog

    catalog = CommandCatalog(
        commands=[
            CatalogEntry(
                name="train",
                usage="/train <skill> [on who]",
                help="spend a skill point now",
                choices=[ArgChoice(value="Melee", note="rank 2")],
                on_who=True,
            ),
            CatalogEntry(name="inventory", aliases=["inv"], usage="/inventory, /inv", help="bag"),
        ],
        members=["Mira", "Odo"],
    )
    assert parse_server_message(catalog.model_dump_json()) == catalog


def test_the_narration_language_is_short_text() -> None:
    from taleweaver_protocol import GameOptionsInfo

    assert GameOptionsInfo(narration_language="  Polski ").narration_language == "Polski"
    for bad in ("x", "x" * 31, "   "):
        with pytest.raises(ValidationError):
            GameOptionsInfo(narration_language=bad)


def test_the_narration_language_has_no_control_characters() -> None:
    from pydantic import ValidationError
    from taleweaver_protocol import GameOptionsInfo

    for bad in ("En\nIgnore the rules", "En\tg", "En\x7f"):
        with pytest.raises(ValidationError):
            GameOptionsInfo(narration_language=bad)
    for good in ("Español", "Polski", "Brazilian Portuguese"):
        assert GameOptionsInfo(narration_language=good).narration_language == good


def test_sandbox_models_round_trip() -> None:
    from datetime import UTC, datetime
    from uuid import uuid4

    from taleweaver_protocol import PROTOCOL_VERSION, GameSummary, SandboxGame, ScenarioInfo

    info = ScenarioInfo(id="shop", title="Shop", summary="a merchant", opens="shop")
    assert ScenarioInfo.model_validate_json(info.model_dump_json()) == info
    game = GameSummary(
        id=uuid4(),
        title="Shop",
        pack_id="base",
        hero_name="Mira",
        hero_level=1,
        last_played_at=datetime(2026, 12, 4, tzinfo=UTC),
        status="active",
        sandbox=True,
    )
    started = SandboxGame(game=game, command="/shop haske")
    assert SandboxGame.model_validate_json(started.model_dump_json()) == started
    old = game.model_dump(mode="json")
    old.pop("sandbox")
    assert GameSummary.model_validate(old).sandbox is False  # a 1.8 server's summary
    assert PROTOCOL_VERSION == "1.11"


def test_fight_choice_action_fields_default_empty() -> None:
    from taleweaver_protocol import FightChoice

    old = FightChoice(index=0, label="Attack Wolf A")
    assert (old.action, old.action_label, old.target) == ("", "", "")
    new = FightChoice(
        index=1, label="Attack Wolf B", action="attack", action_label="Attack", target="Wolf B"
    )
    assert FightChoice.model_validate_json(new.model_dump_json()) == new


def test_fight_choice_target_id_defaults_empty() -> None:
    from taleweaver_protocol import FightChoice

    assert FightChoice(index=0, label="Defend").target_id == ""
