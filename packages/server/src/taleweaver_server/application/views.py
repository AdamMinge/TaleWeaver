"""Protocol view models built from domain objects (the server computes what clients show)."""

from typing import TYPE_CHECKING
from uuid import UUID

from taleweaver_engine.character import (
    CharacterSheet,
    current_hp_mp,
    effective_attribute,
    equipment_modifiers,
    sheet_stats,
)
from taleweaver_engine.content import Ability, Item, Skill, Slot
from taleweaver_engine.economy.prices import price_of
from taleweaver_engine.equipment import stat_numbers
from taleweaver_engine.progression import xp_to_next
from taleweaver_engine.registry import Registry
from taleweaver_engine.stats import Attribute
from taleweaver_protocol import GameSummary, Panel, StatusLine, StoryBlock, UserInfo

from taleweaver_server.domain.models import LUCK_MAX, Game, StoredBlock, User
from taleweaver_server.domain.pictures import PictureKind

from .pictures.paths import game_picture

if TYPE_CHECKING:
    from .games import GameWorld
    from .metering import SpendReport


def user_info(user: User, *, pictures: bool = False) -> UserInfo:
    return UserInfo(id=user.id, username=user.username, role=user.role.value, pictures=pictures)


def game_summary(game: Game, hero: CharacterSheet) -> GameSummary:
    return GameSummary(
        id=game.id,
        title=game.title,
        pack_id=game.chain[-1].pack_id,
        hero_name=hero.name,
        hero_level=hero.level,
        last_played_at=game.last_played_at,
        status=game.status.value,
        sandbox=bool(game.options.sandbox),
        hero_picture=game_picture(game.id, "member", hero.id),
    )


def party_panel(world: "GameWorld") -> Panel:
    rows = []
    for sheet in world.party:
        stats = sheet_stats(sheet, world.registry)
        hp, mp = current_hp_mp(sheet, stats)
        rows.append(
            (f"{sheet.name} L{sheet.level}", f"HP {hp}/{stats.max_hp} · MP {mp}/{stats.max_mp}")
        )
    pictures = [game_picture(world.game.id, "member", sheet.id) for sheet in world.party]
    return Panel(panel="party", title="Party", rows=rows, pictures=pictures)


def inventory_panel(world: "GameWorld") -> Panel:
    def name(item_id: str) -> str:
        item = world.registry.find(Item, item_id)
        return item.name if item else item_id

    rows = sorted((name(i), str(n)) for i, n in world.inventory.items())
    rows.append(("Purse", f"{world.state.coins} {world.game.currency}"))
    return Panel(panel="inventory", title="Inventory", rows=rows)


def sheet_panel(world: "GameWorld", sheet: CharacterSheet) -> Panel:
    stats = sheet_stats(sheet, world.registry)
    hp, mp = current_hp_mp(sheet, stats)
    rows = [
        ("Level", str(sheet.level)),
        ("XP", f"{sheet.xp} / {xp_to_next(sheet.level)}"),
        ("HP", f"{hp}/{stats.max_hp}"),
        ("MP", f"{mp}/{stats.max_mp}"),
        *stat_numbers(sheet, world.registry).items(),
        ("Attribute points", str(sheet.attribute_points)),
        ("Skill points", str(sheet.skill_points)),
        ("Ability picks", str(sheet.ability_picks)),
    ]
    return Panel(panel="sheet", title=_title(sheet), rows=rows)


def _title(sheet: CharacterSheet) -> str:
    return f"{sheet.name} L{sheet.level}"


def stats_panel(world: "GameWorld", sheet: CharacterSheet) -> Panel:
    mods = equipment_modifiers(sheet, world.registry)
    rows = []
    for attr in Attribute:
        base, worn = sheet.attributes.get(attr), effective_attribute(sheet, attr, mods)
        rows.append((attr.value.title(), str(base) if base == worn else f"{base} ({worn})"))
    return Panel(panel="stats", title=_title(sheet), rows=rows)


def skills_panel(world: "GameWorld", sheet: CharacterSheet) -> Panel:
    rows = []
    for skill_id, rank in sheet.skills.items():
        skill = world.registry.find(Skill, skill_id)
        name = skill.name if skill else skill_id
        rows.append((name, f"{rank} · {skill.attribute.value}" if skill else str(rank)))
    return Panel(panel="skills", title=_title(sheet), rows=rows or [("—", "no skills yet")])


def abilities_panel(world: "GameWorld", sheet: CharacterSheet) -> Panel:
    def describe(ability_id: str) -> tuple[str, str]:
        ability = world.registry.find(Ability, ability_id)
        if ability is None:
            return ability_id, "?"
        return ability.name, f"{ability.cost.mp} MP · {ability.target.value.replace('_', ' ')}"

    rows = [describe(a) for a in sheet.abilities]
    rows += [
        (describe(a)[0], "can learn") for a in sheet.known_abilities if a not in sheet.abilities
    ]
    return Panel(panel="abilities", title=_title(sheet), rows=rows or [("—", "no abilities yet")])


WORN_SLOTS = (Slot.MAIN_HAND, Slot.OFF_HAND, Slot.ARMOR, Slot.ACCESSORY)


def gear_panel(world: "GameWorld", sheet: CharacterSheet) -> Panel:
    def name(item_id: str | None) -> str:
        if item_id is None:
            return "—"
        item = world.registry.find(Item, item_id)
        return item.name if item else item_id

    rows = [
        (slot.value.replace("_", " ").capitalize(), name(sheet.equipment.get(slot)))
        for slot in WORN_SLOTS
    ]
    return Panel(panel="gear", title=_title(sheet), rows=rows)


def cost_panel(report: "SpendReport") -> Panel:
    return Panel(
        panel="cost",
        title="Play budget",
        rows=[
            ("Today", f"${report.today:.2f} of ${report.daily_limit:.2f}"),
            ("This month", f"${report.month:.2f} of ${report.monthly_limit:.2f}"),
        ],
    )


SPEAKER_KINDS: dict[str, PictureKind] = {"member": "member", "entity": "entity"}


def speaker_picture(game_id: UUID, ref: str | None) -> str:
    """The portrait of whoever a block's `speaker_ref` names ("" for none)."""
    kind, _, subject = (ref or "").partition("/")
    return game_picture(game_id, SPEAKER_KINDS[kind], subject) if kind in SPEAKER_KINDS else ""


def story_block(block: StoredBlock) -> StoryBlock:
    return StoryBlock(
        seq=block.seq,
        kind=block.kind,
        text=block.text,
        speaker=block.speaker,
        tone=block.tone,
        turn=block.turn,
        speaker_picture=speaker_picture(block.game_id, block.speaker_ref),
        roll=block.roll,
    )


def status_line(world: "GameWorld") -> StatusLine:
    hero = world.party[0]
    stats = sheet_stats(hero, world.registry)
    hp, mp = current_hp_mp(hero, stats)
    here = next((e for e in world.entities if e.id == world.state.location_id), None)
    return StatusLine(
        hero=hero.name,
        level=hero.level,
        hp=hp,
        max_hp=stats.max_hp,
        mp=mp,
        max_mp=stats.max_mp,
        coins=world.state.coins,
        currency=world.game.currency,
        day=world.state.clock.day,
        hour=world.state.clock.hour,
        place=here.name if here is not None and not here.secret else "",
        hero_picture=game_picture(world.game.id, "member", hero.id),
        place_picture=(
            game_picture(world.game.id, "entity", here.id)
            if here is not None and not here.secret
            else ""
        ),
        luck=world.state.luck,
        luck_max=LUCK_MAX,
        lucky=world.state.lucky,
    )


def item_rows(item: Item, registry: Registry) -> list[tuple[str, str]]:
    """What an item is and does, as label/value rows (a look, the loot screen)."""
    rows = [("Slot", item.slot.value.replace("_", " "))]
    if item.attack is not None:
        rows.append(("Attack", f"{item.attack.source} {item.attack.power}"))
    if item.modifiers:
        rows.append(("Modifiers", ", ".join(f"{k} {v:+d}" for k, v in item.modifiers.items())))
    if item.use is not None:
        uses = [
            f"{e.effect_key} {power}" if (power := getattr(e, "power", None)) else e.effect_key
            for e in item.use.effects
        ]
        rows.append(("Use", ", ".join(uses)))
    rows.append(("Price", str(price_of(item, registry))))
    return rows
