"""The client's own slash commands; every other `/name` goes to the server, whose
registry answers it. `/help` shows both lists. Play acts on these by name."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class LocalCommand:
    name: str
    usage: str
    help: str


_COMMANDS = (
    LocalCommand("quit", "/quit", "back to your games"),  # test mode: "back to the scenarios"
    LocalCommand("clear", "/clear", "clear the screen (the story itself is kept)"),
)
LOCAL_COMMANDS: Mapping[str, LocalCommand] = {c.name: c for c in _COMMANDS}


def local_command(name: str) -> LocalCommand | None:
    return LOCAL_COMMANDS.get(name.lower())


def local_help(test_mode: bool = False) -> list[tuple[str, str]]:
    """The client's own commands; in test mode /quit goes back to the scenario list."""
    rows = [(c.usage, c.help) for c in _COMMANDS]
    if test_mode:
        rows = [(u, "back to the scenarios" if u == "/quit" else h) for u, h in rows]
    return rows
