"""The play WebSocket: JSON text frames, discriminated by `type`."""

from typing import Annotated, Any, Final, Literal

from pydantic import Discriminator, Field, StringConstraints, Tag, TypeAdapter, model_validator

from ._base import WireModel
from .games import GameSummary

CLOSE_BAD_HANDSHAKE: Final = 4000  # the first frame wasn't a valid Hello
CLOSE_REPLACED: Final = 4001  # the game was opened on another connection
CLOSE_UNAUTHORIZED: Final = 4003
CLOSE_NOT_FOUND: Final = 4004
CLOSE_INCOMPATIBLE: Final = 4009  # protocol major versions differ

# --- client -> server ---------------------------------------------------------------


class Hello(WireModel):
    type: Literal["hello"] = "hello"
    protocol_version: str
    after_seq: int = 0  # resync: story blocks after this one


class Action(WireModel):
    """What the player does, in their own words."""

    type: Literal["action"] = "action"
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Command(WireModel):
    """A slash command the server answers with data (/party, /inventory, ...)."""

    type: Literal["command"] = "command"
    name: str
    args: list[str] = Field(default_factory=list)


class ScreenIntent(WireModel):
    """The player's pick on an open mechanic screen: the index of one offered choice."""

    type: Literal["intent"] = "intent"
    screen: Literal["fight"]
    choice: int
    step: int  # the step of the screen it answers: a stale one is refused


class ShopIntent(WireModel):
    """A change on the shop screen: the whole basket each time (the server prices it and
    echoes it back clamped to what's possible)."""

    type: Literal["shop"] = "shop"
    merchant: str  # the merchant's entity id
    action: Literal["look", "haggle", "pay"]
    buys: dict[str, int] = Field(default_factory=dict)  # item id -> how many to buy
    sells: dict[str, int] = Field(default_factory=dict)  # item id -> how many to sell
    member: str = ""  # whose gear the comparison card uses ("" = the hero)


class GearIntent(WireModel):
    """A change on the gear screen: it happens at once."""

    type: Literal["gear"] = "gear"
    member: str  # whose gear
    action: Literal["look", "wear", "take_off", "use"]
    item: str = ""  # wear and use: an item in the bag
    slot: str = ""  # take_off: the slot


class LevelUpIntent(WireModel):
    """A staged level-up plan: looked at, or saved all at once."""

    type: Literal["levelup"] = "levelup"
    member: str
    action: Literal["look", "save"]
    raises: dict[str, int] = Field(default_factory=dict)  # attribute -> points
    ranks: dict[str, int] = Field(default_factory=dict)  # skill id -> ranks
    learn: list[str] = Field(default_factory=list)  # ability ids


ClientMessage = Annotated[
    Hello | Action | Command | ScreenIntent | ShopIntent | GearIntent | LevelUpIntent,
    Field(discriminator="type"),
]

# --- server -> client ---------------------------------------------------------------


class Welcome(WireModel):
    type: Literal["welcome"] = "welcome"
    game: GameSummary
    currency: str


StoryKind = Literal["narration", "dialogue", "roll", "change", "system", "player"]
Tone = Literal["good", "mixed", "bad"]  # how a roll went, for colouring it


class RollSide(WireModel):
    """One side of a roll: who rolled, the die, what was added, and the total."""

    name: str  # who rolled
    natural: int  # the die that counts
    dropped: int | None = None  # the other die, when luck rolled two and kept the better
    bonuses: list[tuple[str, int]] = Field(default_factory=list)  # ("Presence", 3)
    total: int


class RollView(WireModel):
    """A roll as the rules settled it (since 1.12): one side against a difficulty, or two
    sides against each other."""

    die: int = 20  # its sides
    sides: list[RollSide]
    dc: int | None = None  # the difficulty one side rolled against; None when opposed
    outcome: str  # "critical", "success", "partial", "fail", or who won
    reason: str = ""  # why it was rolled


class StoryBlock(WireModel):
    type: Literal["story"] = "story"
    seq: int | None  # None: not stored (yet)
    kind: StoryKind
    text: str
    speaker: str | None = None
    tone: Tone | None = None
    turn: int | None = None  # the turn it belongs to (since 1.8); None: not known
    speaker_picture: str = ""  # since 1.12: the speaker's portrait, a path under the API root
    roll: RollView | None = None  # since 1.12: a roll's dice (kind "roll"); None: text only


class NarrationChunk(WireModel):
    """Narration as it is written; the turn's stored blocks replace it when they arrive."""

    type: Literal["narration_chunk"] = "narration_chunk"
    text: str


class TurnDone(WireModel):
    type: Literal["turn_done"] = "turn_done"
    suggestions: list[str] = Field(default_factory=list)


class Panel(WireModel):
    """A side-panel view the server computed: a title and label/value rows."""

    type: Literal["panel"] = "panel"
    panel: str
    title: str
    rows: list[tuple[str, str]]
    picture: str = ""  # since 1.11: its picture, a path under the API root ("": none)
    pictures: list[str] = Field(
        default_factory=list
    )  # since 1.11: one per row, for rows that are people (the party)


class StatusLine(WireModel):
    """The hero at a glance, computed by the server; the newest one is current."""

    type: Literal["status"] = "status"
    hero: str
    level: int
    hp: int
    max_hp: int
    mp: int
    max_mp: int
    coins: int
    currency: str
    day: int
    hour: int
    place: str  # "" when unknown or secret
    hero_picture: str = ""  # since 1.11: pictures, paths under the API root ("": none)
    place_picture: str = ""
    luck: int = 0  # since 1.12: luck points to spend, of luck_max
    luck_max: int = 0
    lucky: bool = False  # the next roll spends a point: two dice, the better kept


class FightCombatant(WireModel):
    id: str
    name: str
    side: Literal["party", "enemy"]
    hp: int
    max_hp: int
    mp: int
    max_mp: int
    alive: bool
    boss: bool
    statuses: list[str]  # "Bleeding x2" (a multiplication sign) when stacked
    known: list[str] = Field(
        default_factory=list
    )  # weaknesses and resistances learned so far: "weak: Fire"
    picture: str = ""  # since 1.11: its picture, a path under the API root ("": none)


class FightChoice(WireModel):
    index: int
    label: str  # "Attack Wolf A", "Fireball → all foes", "Defend", "Flee"
    group: Literal["actions", "abilities", "items", "approach"] = "actions"  # approach: 1.12
    detail: str = ""  # "4 MP · cooldown 2 · Strikes every foe", "2 left"
    # Since 1.10: choices of one action share `action`, so a client can ask the action first
    # and the target second; "" from older servers (each choice is then its own action).
    action: str = ""  # "attack", "ability:fireball", "item:potion", "defend", "flee"
    action_label: str = ""  # "Attack", "Fireball", "Use Potion"
    target: str = ""  # "Wolf A", "all foes", "Mira"; "" when there's none or it's random
    target_id: str = ""  # the one combatant targeted (names can repeat); "" for none or several


class FightView(WireModel):
    """A fight as the server sees it, every number computed: the client only draws it."""

    kind: Literal["fight"] = "fight"
    actor: str  # whose turn (a party member's name); "" when the fight is over
    combatants: list[FightCombatant]
    next_up: list[str]  # the next names on the timeline
    choices: list[FightChoice]
    log: list[str]  # what happened since the last choice (at most 30 lines)
    outcome: Literal["", "victory", "defeat", "fled", "avoided"]  # avoided: since 1.12
    rating: str  # how dangerous it looked at the start
    step: int  # moves made so far (-1 before it starts): an intent echoes it back
    turn_order: list[str] = Field(
        default_factory=list
    )  # combatant ids, in the same order as next_up
    taunt: str = ""  # the boss's latest shouted line, as logged
    approach: bool = False  # since 1.12: not started yet; the choices are how to meet it


class LootItem(WireModel):
    name: str
    count: int
    rows: list[tuple[str, str]]  # what it does: ("Slot", "consumable"), ("Use", "heal 10")
    picture: str = ""  # since 1.11: its picture, a path under the API root ("": none)


class LootView(WireModel):
    """What a won fight dropped (already in the bag)."""

    kind: Literal["loot"] = "loot"
    items: list[LootItem]  # in the order they dropped, each item once
    coins: int
    currency: str


def _view_kind(view: Any) -> str:
    """A view's kind; a 1.3 server's fight view has none, so "fight" is the default."""
    if isinstance(view, dict):
        return str(view.get("kind", "fight"))
    return str(getattr(view, "kind", "fight"))


class ShopLine(WireModel):
    """One ware, or one thing in the bag, as the shop shows it."""

    item: str
    name: str
    price: int  # each: what the party pays (wares) or the merchant offers (bag)
    count: int  # left after the basket: stock (wares) or held (bag)
    basket: int  # how many are in the basket
    note: str = ""  # "sold out", "won't buy", or why the chosen member can't wear it
    about: list[tuple[str, str]]  # what it is: ("Slot", "main hand"), ("Price", "12")
    compare: list[tuple[str, str]] = Field(default_factory=list)  # ("Attack", "4 -> 6")
    picture: str = ""  # since 1.11: its picture, a path under the API root ("": none)


class ShopView(WireModel):
    """A merchant's shop with the party's basket priced: the client only draws it."""

    kind: Literal["shop"] = "shop"
    merchant: str
    merchant_name: str
    attitude: str
    haggle: str  # today's haggle line, "" when there was none today
    can_haggle: bool
    member: str  # whose gear the comparison uses
    members: list[tuple[str, str]]  # (id, name) of the living party
    wares: list[ShopLine]
    bag: list[ShopLine]
    buys: dict[str, int]  # the basket as the server took it (clamped)
    sells: dict[str, int]
    total: int  # net: positive means the party pays
    coins: int
    currency: str
    problem: str  # why it can't be paid now, "" when it can
    done: str  # the last trade or haggle line


class WornLine(WireModel):
    slot: str  # "main_hand"
    label: str  # "Main hand"
    item: str  # "" when nothing is worn there
    name: str
    about: list[tuple[str, str]]
    compare: list[tuple[str, str]]  # what taking it off changes
    picture: str = ""  # since 1.11: its picture, a path under the API root ("": none)


class GearLine(WireModel):
    item: str
    name: str
    count: int
    action: Literal["wear", "drink", ""]
    note: str  # why it can't be worn or used now, or ""
    about: list[tuple[str, str]]
    compare: list[tuple[str, str]]  # what wearing it changes
    picture: str = ""  # since 1.11: its picture, a path under the API root ("": none)


class GearView(WireModel):
    """One member's worn slots beside the party's bag."""

    kind: Literal["gear"] = "gear"
    member: str
    members: list[tuple[str, str]]  # (id, name)
    worn: list[WornLine]
    bag: list[GearLine]
    stats: list[tuple[str, str]]
    hp: str  # "30/44"
    mp: str
    done: str  # the last change's line


class LevelRow(WireModel):
    id: str
    name: str
    value: int  # the attribute's value or the skill's rank (0 for abilities)
    staged: int
    can_add: bool
    note: str  # "max", "needs level 3", an ability's cost and description, or ""


class LevelUpView(WireModel):
    """One member's points and what a staged plan would do."""

    kind: Literal["levelup"] = "levelup"
    member: str
    members: list[tuple[str, str]]
    level: int
    xp: str  # "40/100"
    attribute_points: int  # left after the staged plan
    skill_points: int
    ability_picks: int
    attributes: list[LevelRow]
    skills: list[LevelRow]
    abilities: list[LevelRow]
    raises: dict[str, int]  # the staged plan as the server took it
    ranks: dict[str, int]
    learn: list[str]
    preview: list[tuple[str, str]]  # (stat, "before -> after"), what changes
    problem: str  # why it can't be saved, or ""
    done: str


class CampMember(WireModel):
    id: str
    name: str
    level: int
    hp: str
    mp: str
    xp: str
    points: int  # to spend
    down: bool
    picture: str = ""  # since 1.11: its picture, a path under the API root ("": none)


class CampView(WireModel):
    """The party at a glance."""

    kind: Literal["camp"] = "camp"
    members: list[CampMember]
    when: str  # "Day 3, 18:00"
    place: str  # "" when unknown
    usable: list[str]  # what in the bag can be used now: "Potion x2"


ScreenView = Annotated[
    Annotated[FightView, Tag("fight")]
    | Annotated[LootView, Tag("loot")]
    | Annotated[ShopView, Tag("shop")]
    | Annotated[GearView, Tag("gear")]
    | Annotated[LevelUpView, Tag("levelup")]
    | Annotated[CampView, Tag("camp")],
    Discriminator(_view_kind),
]


class ScreenState(WireModel):
    """An open mechanic screen and everything it shows."""

    type: Literal["screen"] = "screen"
    screen: Literal["fight", "loot", "shop", "gear", "levelup", "camp"]
    view: ScreenView

    @model_validator(mode="after")
    def _screen_matches_view(self) -> "ScreenState":
        if self.screen != self.view.kind:
            raise ValueError(f"a {self.screen} screen can't show a {self.view.kind} view")
        return self


class ArgChoice(WireModel):
    """A value that fits a command's argument now, with a short note."""

    value: str
    note: str = ""


class CatalogEntry(WireModel):
    name: str
    aliases: list[str] = Field(default_factory=list)
    usage: str
    help: str
    choices: list[ArgChoice] = Field(default_factory=list)  # empty: free text, or none
    on_who: bool = False  # after the argument, " on " takes a party member


class CommandCatalog(WireModel):
    """Every command the player may use and what fits each now (since 1.8; sent only to
    clients that speak it)."""

    type: Literal["catalog"] = "catalog"
    commands: list[CatalogEntry]
    members: list[str] = Field(default_factory=list)  # the party's names, the hero first


class Notice(WireModel):
    type: Literal["notice"] = "notice"
    text: str


class ErrorMessage(WireModel):
    type: Literal["error"] = "error"
    code: str
    message: str


ServerMessage = Annotated[
    Welcome
    | StoryBlock
    | NarrationChunk
    | TurnDone
    | Panel
    | StatusLine
    | ScreenState
    | Notice
    | ErrorMessage
    | CommandCatalog,
    Field(discriminator="type"),
]

_CLIENT: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)
_SERVER: TypeAdapter[ServerMessage] = TypeAdapter(ServerMessage)


def parse_client_message(raw: str | bytes) -> ClientMessage:
    return _CLIENT.validate_json(raw)


def parse_server_message(raw: str | bytes) -> ServerMessage:
    return _SERVER.validate_json(raw)
