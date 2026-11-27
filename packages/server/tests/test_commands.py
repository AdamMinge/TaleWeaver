"""The play commands, through the registry, over in-memory storage."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest
from api_helpers import MemoryApp, memory_app
from fakes import memory_uow_factory
from taleweaver_engine.character import from_archetype
from taleweaver_engine.content import Archetype
from taleweaver_protocol import ErrorMessage, Panel, ServerMessage
from taleweaver_server.application.commands import (
    CommandContext,
    CommandRegistry,
    default_commands,
)
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import User, UserRole


@dataclass
class Table:
    m: MemoryApp
    game_id: Any
    player: User

    async def run(self, line: str, user: User | None = None) -> list[ServerMessage]:
        name, *args = line.lstrip("/").split()
        return await self.m.services.commands.run(self.game_id, user or self.player, name, args)

    async def panel(self, line: str) -> Panel:
        (reply,) = await self.run(line)
        assert isinstance(reply, Panel), reply
        return reply

    async def error(self, line: str, user: User | None = None) -> ErrorMessage:
        (reply,) = await self.run(line, user)
        assert isinstance(reply, ErrorMessage), reply
        return reply


async def table(*companions: tuple[str, str]) -> Table:
    m = memory_app()
    player = await m.add_user()
    await m.publish_base_pack()
    game_id = await m.services.create_game.execute(
        NewGame(
            owner_id=player.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
        )
    )
    async with memory_uow_factory(m.store)() as uow:
        registry = await uow.content.registry(game_id)
        for position, (id, name) in enumerate(companions, 1):
            sheet = from_archetype(registry.get(Archetype, "scout"), id, name)
            await uow.party.add(game_id, sheet, position=position, is_hero=False)
        await uow.commit()
    return Table(m, game_id, player)


def rows(panel: Panel) -> dict[str, str]:
    return dict(panel.rows)


async def test_sheet_stats_skills_abilities_gear_for_hero_and_companion() -> None:
    t = await table(("haske", "Old Haske"))
    sheet = rows(await t.panel("/sheet"))
    assert sheet["Level"] == "1" and sheet["XP"] == "0 / 100"
    assert sheet["HP"] == "44/44" and sheet["MP"] == "11/11"
    assert "Defense" in sheet and sheet["Attribute points"] == "0"
    stats = await t.panel("/stats")
    assert stats.panel == "stats" and rows(stats)["Might"] == "4"
    assert rows(await t.panel("/skills"))["Melee"] == "2 · might"
    assert rows(await t.panel("/abilities")) == {"—": "no abilities yet"}
    gear = rows(await t.panel("/gear"))
    assert gear["Main hand"] == "Sword" and gear["Off hand"] == "—"
    haske = await t.panel("/stats ha")
    assert haske.title.startswith("Old Haske") and rows(haske)["Agility"] == "4"


async def test_unknown_member_and_ambiguous_prefix_are_command_errors() -> None:
    t = await table(("haske", "Old Haske"), ("hal", "Hal"))
    nobody = await t.error("/sheet nobody")
    assert (
        nobody.code == "bad_command" and nobody.message == "No one in the party is called nobody."
    )
    both = await t.error("/sheet ha")
    assert both.message.startswith("Which one?") and "Hal" in both.message
    long = await t.error("/sheet " + "x" * 300)
    assert len(long.message) < 100


async def test_aliases_and_case() -> None:
    t = await table()
    assert (await t.panel("/INV")).panel == "inventory"
    assert (await t.panel("/Party")).panel == "party"


@dataclass(frozen=True)
class Secret:
    name: str = "secretdoor"
    aliases: tuple[str, ...] = ()
    usage: str = "/secretdoor"
    help: str = "for admins"
    admin_only: bool = True

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        return [Panel(panel="debug", title="Behind the door", rows=[])]


def with_secret_door(t: Table) -> CommandRegistry:
    s = t.m.services
    return CommandRegistry(
        [*default_commands(s.cost_report), Secret()],
        s.load_world,
        memory_uow_factory(t.m.store),
        s.clock,
    )


async def test_unknown_and_admin_only_look_the_same_to_players() -> None:
    t = await table()
    registry = with_secret_door(t)
    hidden = await registry.run(t.game_id, t.player, "secretdoor", [])
    nope = await registry.run(t.game_id, t.player, "nope", [])
    assert isinstance(hidden[0], ErrorMessage) and isinstance(nope[0], ErrorMessage)
    assert hidden[0].code == nope[0].code == "unknown_command"
    assert hidden[0].message.replace("secretdoor", "X") == nope[0].message.replace("nope", "X")
    admin = t.player.model_copy(update={"role": UserRole.ADMIN})
    (opened,) = await registry.run(t.game_id, admin, "secretdoor", [])
    assert isinstance(opened, Panel) and opened.title == "Behind the door"


async def test_help_lists_what_this_user_may_run() -> None:
    t = await table()
    registry = with_secret_door(t)
    (player_help,) = await registry.run(t.game_id, t.player, "help", [])
    admin = t.player.model_copy(update={"role": UserRole.ADMIN})
    (admin_help,) = await registry.run(t.game_id, admin, "help", [])
    assert isinstance(player_help, Panel) and isinstance(admin_help, Panel)
    usages = [u for u, _ in player_help.rows]
    assert "/sheet [who]" in usages and "/secretdoor" not in usages
    assert "/retry" in usages  # the GM's own command is listed too
    assert "/secretdoor" in [u for u, _ in admin_help.rows]


@pytest.mark.parametrize("line", ["/cost"])
async def test_cost_still_answers(line: str) -> None:
    t = await table()
    assert rows(await t.panel(line))["Today"].startswith("$0.00")
