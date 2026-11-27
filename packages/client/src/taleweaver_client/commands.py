"""The client's own slash commands; every other `/name` goes to the server, whose
registry answers it. `/help` shows both lists."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol


class Host(Protocol):
    """What a local command may ask of the play screen."""

    async def leave(self) -> None: ...
    def clear_story(self) -> None: ...


@dataclass(frozen=True)
class LocalCommand:
    name: str
    usage: str
    help: str
    run: Callable[[Host, list[str]], Awaitable[None]] = field(compare=False)
    aliases: tuple[str, ...] = ()


async def _quit(host: Host, args: list[str]) -> None:
    await host.leave()


async def _clear(host: Host, args: list[str]) -> None:
    host.clear_story()


_COMMANDS = (
    LocalCommand("quit", "/quit, /q", "back to your games", _quit, aliases=("q", "exit")),
    LocalCommand("clear", "/clear", "clear the story view (the story itself is kept)", _clear),
)
LOCAL_COMMANDS: Mapping[str, LocalCommand] = {c.name: c for c in _COMMANDS}
_BY_NAME = {name: c for c in _COMMANDS for name in (c.name, *c.aliases)}


def local_command(name: str) -> LocalCommand | None:
    return _BY_NAME.get(name.lower())


def local_help() -> list[tuple[str, str]]:
    return [(c.usage, c.help) for c in _COMMANDS]
