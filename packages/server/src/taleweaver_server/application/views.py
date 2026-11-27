"""Protocol view models built from domain objects (the server computes what clients show)."""

from typing import TYPE_CHECKING

from taleweaver_engine.character import CharacterSheet, current_hp_mp, sheet_stats
from taleweaver_engine.content import Item
from taleweaver_engine.equipment import stat_numbers
from taleweaver_protocol import GameSummary, Panel, StatusLine, StoryBlock, UserInfo

from taleweaver_server.domain.models import Game, StoredBlock, User

if TYPE_CHECKING:
    from .games import GameWorld
    from .metering import SpendReport

COMMANDS: tuple[tuple[str, str], ...] = (
    ("/party", "your party: HP and MP"),
    ("/inventory, /inv", "the party's bag and purse"),
    ("/sheet", "your hero's stats"),
    ("/retry", "tell the last turn again, in new words"),
    ("/cost", "what your play has cost today and this month"),
    ("/help", "this list"),
)


def user_info(user: User) -> UserInfo:
    return UserInfo(id=user.id, username=user.username, role=user.role.value)


def game_summary(game: Game, hero: CharacterSheet) -> GameSummary:
    return GameSummary(
        id=game.id,
        title=game.title,
        pack_id=game.chain[-1].pack_id,
        hero_name=hero.name,
        hero_level=hero.level,
        last_played_at=game.last_played_at,
        status=game.status.value,
    )


def party_panel(world: "GameWorld") -> Panel:
    rows = []
    for sheet in world.party:
        stats = sheet_stats(sheet, world.registry)
        hp, mp = current_hp_mp(sheet, stats)
        rows.append(
            (f"{sheet.name} L{sheet.level}", f"HP {hp}/{stats.max_hp} · MP {mp}/{stats.max_mp}")
        )
    return Panel(panel="party", title="Party", rows=rows)


def inventory_panel(world: "GameWorld") -> Panel:
    def name(item_id: str) -> str:
        item = world.registry.find(Item, item_id)
        return item.name if item else item_id

    rows = sorted((name(i), str(n)) for i, n in world.inventory.items())
    rows.append(("Purse", f"{world.state.coins} {world.game.currency}"))
    return Panel(panel="inventory", title="Inventory", rows=rows)


def sheet_panel(world: "GameWorld") -> Panel:
    hero = world.party[0]
    rows = list(stat_numbers(hero, world.registry).items())
    return Panel(panel="sheet", title=f"{hero.name} L{hero.level}", rows=rows)


def help_panel() -> Panel:
    return Panel(panel="help", title="Commands", rows=list(COMMANDS))


def cost_panel(report: "SpendReport") -> Panel:
    return Panel(
        panel="cost",
        title="Play budget",
        rows=[
            ("Today", f"${report.today:.2f} of ${report.daily_limit:.2f}"),
            ("This month", f"${report.month:.2f} of ${report.monthly_limit:.2f}"),
        ],
    )


def story_block(block: StoredBlock) -> StoryBlock:
    return StoryBlock(
        seq=block.seq, kind=block.kind, text=block.text, speaker=block.speaker, tone=block.tone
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
    )
