"""The play screen's slash commands: one registry of small command objects.

Each command has one name, a usage line and help text, and answers with protocol
messages (usually one Panel). `/help` is built from the registry, so it never drifts.
Admin-only commands are invisible to players: asking for one is "unknown command".
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from taleweaver_protocol import CommandCatalog, ErrorMessage, Panel, ServerMessage

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.ports import Clock, Embedder, UnitOfWorkFactory

from .catalog_commands import command_catalog
from .command_base import (
    Command,
    CommandContext,
    CommandError,
    PanelCommand,
    echo,
    of_member,
    of_world,
)
from .games import GameWorld, LoadGameWorld
from .gear import GearCommand
from .knowledge import knowledge_commands
from .levelup import levelling_commands
from .luck import LuckCommand
from .metering import CostReport
from .trade import ShopCommand
from .views import (
    abilities_panel,
    cost_panel,
    gear_panel,
    inventory_panel,
    party_panel,
    sheet_panel,
    skills_panel,
    stats_panel,
)

COMMAND_FAILED = "That didn't work — please try again."
log = logging.getLogger(__name__)
GM_COMMANDS = (  # answered by the GM
    ("/retry", "tell the last turn again, in new words"),
    ("/fate <what>", "spend a point of luck to make a small thing true"),
)


def default_commands(cost_report: CostReport, model: Command | None = None) -> list[Command]:
    async def cost(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return cost_panel(await cost_report.execute(ctx.user.id))

    return [
        PanelCommand("party", "/party", "your party: HP and MP", of_world(party_panel)),
        PanelCommand(
            "inventory", "/inventory", "the party's bag and purse", of_world(inventory_panel)
        ),
        PanelCommand("sheet", "/sheet [who]", "level, XP and every stat", of_member(sheet_panel)),
        PanelCommand("stats", "/stats [who]", "the five attributes", of_member(stats_panel)),
        PanelCommand("skills", "/skills [who]", "skills and their ranks", of_member(skills_panel)),
        PanelCommand(
            "abilities",
            "/abilities [who]",
            "abilities learned and learnable",
            of_member(abilities_panel),
        ),
        PanelCommand("worn", "/worn [who]", "what they wear", of_member(gear_panel)),
        GearCommand(),
        *levelling_commands(),
        PanelCommand("cost", "/cost", "what your play has cost today and this month", cost),
        *knowledge_commands(),
        ShopCommand(),
        LuckCommand(),
        PanelCommand(
            "debug",
            "/debug",
            "the last turn's plan, results and tokens (admins)",
            debug,
            admin_only=True,
        ),
        *([model] if model is not None else []),
    ]


DEBUG_TEXT = 200


async def debug(ctx: CommandContext, args: Sequence[str]) -> Panel:
    """For the operator: the last turn as the GM saw it, secrets and all."""
    game_id = ctx.world.game.id
    async with ctx.uow_factory() as uow:
        last_two = await uow.turns.recent(game_id, 2)
        turn = last_two[-1] if last_two else None
        # A turn's model calls finish before the turn is recorded: count from the one before.
        since = last_two[0].created_at if len(last_two) > 1 else datetime.min.replace(tzinfo=UTC)
        spent = await uow.usage.records(game_id, since) if turn else []
    if turn is None:
        return Panel(panel="debug", title="Debug", rows=[("—", "no turns yet")])
    rows: list[tuple[str, str]] = []
    for round_number, plan in enumerate(turn.plans, 1):
        rows += [
            (f"op {round_number}.{i}", op.model_dump_json()[:DEBUG_TEXT])
            for i, op in enumerate(plan.operations)
        ]
    rows += [(f"→ {r.status}", r.summary) for r in turn.results]
    for record in spent:
        u = record.usage
        rows.append(
            (
                f"tokens {record.role}",
                f"{record.model}: in {u.input_tokens} · out {u.output_tokens} · "
                f"cached {u.cache_read_tokens} · ${record.cost_usd}",
            )
        )
    return Panel(panel="debug", title=f"Turn {turn.number}: {echo(turn.player_input)}", rows=rows)


class CommandRegistry:
    def __init__(
        self,
        commands: Sequence[Command],
        load_world: LoadGameWorld,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        embedder: Embedder | None = None,
    ) -> None:
        self._commands = list(commands)
        self._by_name = {c.name: c for c in self._commands}
        self._load_world, self._uow_factory = load_world, uow_factory
        self._clock, self._embedder = clock, embedder

    def commands_for(self, user: User) -> list[Command]:
        """The commands this player may use."""
        return [c for c in self._commands if self._may(user, c)]

    def catalog(self, world: GameWorld, user: User) -> CommandCatalog:
        return command_catalog(world, user, self)

    def help_rows(self, user: User) -> list[tuple[str, str]]:
        rows = [(c.usage, c.help) for c in self.commands_for(user)]
        rows += [*GM_COMMANDS, ("/help", "this list")]
        return sorted(rows)

    @staticmethod
    def _may(user: User, command: Command) -> bool:
        return not command.admin_only or user.role == UserRole.ADMIN

    async def run(
        self, game_id: UUID, user: User, name: str, args: Sequence[str]
    ) -> list[ServerMessage]:
        key = name.lstrip("/").lower()
        if key == "help":
            return [Panel(panel="help", title="Commands", rows=self.help_rows(user))]
        command = self._by_name.get(key)
        if command is None or not self._may(user, command):
            message = f"unknown command: /{echo(key)} — /help lists them"
            return [ErrorMessage(code="unknown_command", message=message)]
        try:
            world = await self._load_world.execute(game_id, owner_id=user.id)
            ctx = CommandContext(world, user, self._uow_factory, self._clock, self._embedder)
            return await command.run(ctx, args)
        except DomainError as e:  # CommandError included: written for the player
            return [ErrorMessage(code="bad_command", message=str(e))]
        except Exception:  # a bug or an outage: tell the player, keep the connection
            log.exception("command /%s failed in game %s", command.name, game_id)
            return [ErrorMessage(code="command_failed", message=COMMAND_FAILED)]


__all__ = ["Command", "CommandContext", "CommandError", "CommandRegistry", "default_commands"]
