"""The play screen's slash commands: one registry of small command objects (spec §12).

Each command has a name, aliases, a usage line and help text, and answers with protocol
messages (usually one Panel). `/help` is built from the registry, so it never drifts.
Admin-only commands are invisible to players: asking for one is "unknown command".
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from taleweaver_engine.character import CharacterSheet
from taleweaver_protocol import ErrorMessage, Panel, ServerMessage

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.ports import Clock, Embedder, UnitOfWorkFactory

from .games import GameWorld, LoadGameWorld
from .metering import CostReport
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

MAX_ECHO = 40  # characters of the player's own input an error message may repeat
GM_COMMANDS = (("/retry", "tell the last turn again, in new words"),)  # answered by the GM


class CommandError(DomainError):
    """A command that can't run as asked; the message is written for the player."""


@dataclass(frozen=True)
class CommandContext:
    world: GameWorld
    user: User
    uow_factory: UnitOfWorkFactory
    clock: Clock
    embedder: Embedder | None


class Command(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def aliases(self) -> tuple[str, ...]: ...
    @property
    def usage(self) -> str: ...
    @property
    def help(self) -> str: ...
    @property
    def admin_only(self) -> bool: ...

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]: ...


View = Callable[[CommandContext, Sequence[str]], Awaitable[Panel]]


@dataclass(frozen=True)
class PanelCommand:
    """A command whose answer is one panel."""

    name: str
    usage: str
    help: str
    view: View
    aliases: tuple[str, ...] = ()
    admin_only: bool = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        return [await self.view(ctx, args)]


def echo(text: str) -> str:
    """The player's own words, short enough to repeat back."""
    return text if len(text) <= MAX_ECHO else text[: MAX_ECHO - 1] + "…"


def member(world: GameWorld, args: Sequence[str]) -> CharacterSheet:
    """The party member `args` names (by id or name, a prefix will do); the hero if none."""
    if not args:
        return world.party[0]
    wanted = " ".join(args).lower()
    exact = [s for s in world.party if wanted in (s.id.lower(), s.name.lower())]
    if exact:
        return exact[0]
    found = [
        s
        for s in world.party
        if s.id.lower().startswith(wanted) or s.name.lower().startswith(wanted)
    ]
    if not found:
        raise CommandError(f"No one in the party is called {echo(' '.join(args))}.")
    if len(found) > 1:
        raise CommandError("Which one? " + ", ".join(s.name for s in found))
    return found[0]


def _of_member(build: Callable[[GameWorld, CharacterSheet], Panel]) -> View:
    async def view(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return build(ctx.world, member(ctx.world, args))

    return view


def _of_world(build: Callable[[GameWorld], Panel]) -> View:
    async def view(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return build(ctx.world)

    return view


def default_commands(cost_report: CostReport) -> list[Command]:
    async def cost(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return cost_panel(await cost_report.execute(ctx.user.id))

    return [
        PanelCommand("party", "/party", "your party: HP and MP", _of_world(party_panel)),
        PanelCommand(
            "inventory",
            "/inventory, /inv",
            "the party's bag and purse",
            _of_world(inventory_panel),
            aliases=("inv",),
        ),
        PanelCommand("sheet", "/sheet [who]", "level, XP and every stat", _of_member(sheet_panel)),
        PanelCommand("stats", "/stats [who]", "the five attributes", _of_member(stats_panel)),
        PanelCommand("skills", "/skills [who]", "skills and their ranks", _of_member(skills_panel)),
        PanelCommand(
            "abilities",
            "/abilities [who]",
            "abilities learned and learnable",
            _of_member(abilities_panel),
        ),
        PanelCommand("gear", "/gear [who]", "what they wear", _of_member(gear_panel)),
        PanelCommand("cost", "/cost", "what your play has cost today and this month", cost),
    ]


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
        self._by_name = {name: c for c in self._commands for name in (c.name, *c.aliases)}
        self._load_world, self._uow_factory = load_world, uow_factory
        self._clock, self._embedder = clock, embedder

    def help_rows(self, user: User) -> list[tuple[str, str]]:
        rows = [(c.usage, c.help) for c in self._commands if self._may(user, c)]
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
        world = await self._load_world.execute(game_id, owner_id=user.id)
        ctx = CommandContext(world, user, self._uow_factory, self._clock, self._embedder)
        try:
            return await command.run(ctx, args)
        except CommandError as e:
            return [ErrorMessage(code="bad_command", message=str(e))]
