"""The client's own slash commands; every other `/name` goes to the server, whose
registry answers it. `/help` shows both lists. Play acts on these by name."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class LocalCommand:
    name: str
    usage: str
    help: str
    aliases: tuple[str, ...] = ()


_COMMANDS = (
    LocalCommand("quit", "/quit, /q", "back to your games", aliases=("q", "exit")),
    LocalCommand("clear", "/clear", "clear the screen (the story itself is kept)"),
)
LOCAL_COMMANDS: Mapping[str, LocalCommand] = {c.name: c for c in _COMMANDS}
_BY_NAME = {name: c for c in _COMMANDS for name in (c.name, *c.aliases)}


def local_command(name: str) -> LocalCommand | None:
    return _BY_NAME.get(name.lower())


def local_help() -> list[tuple[str, str]]:
    return [(c.usage, c.help) for c in _COMMANDS]
