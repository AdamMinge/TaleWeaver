"""What every play command shares: the context it runs in, its shape, its errors, and
finding the party member a command is about."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from taleweaver_engine.character import CharacterSheet
from taleweaver_protocol import Panel, ServerMessage

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import User
from taleweaver_server.domain.ports import Clock, Embedder, UnitOfWorkFactory

from .games import GameWorld

MAX_ECHO = 40  # characters of the player's own input an error message may repeat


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


def of_member(build: Callable[[GameWorld, CharacterSheet], Panel]) -> View:
    async def view(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return build(ctx.world, member(ctx.world, args))

    return view


def of_world(build: Callable[[GameWorld], Panel]) -> View:
    async def view(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return build(ctx.world)

    return view
