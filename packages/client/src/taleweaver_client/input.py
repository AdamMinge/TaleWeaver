"""What a typed line means: a message for the server, or one of the client's own commands."""

from collections.abc import Sequence
from dataclasses import dataclass

from taleweaver_protocol import Action, Command

from .commands import LocalCommand, local_command


@dataclass(frozen=True)
class Send:
    message: Action | Command


@dataclass(frozen=True)
class RunLocal:
    command: LocalCommand
    args: list[str]


def parse_input(text: str, suggestions: Sequence[str]) -> Send | RunLocal | None:
    """None for an empty line; '/name args' is a client command or goes to the server; a
    number picks a shown suggestion; anything else is what the player does."""
    line = text.strip()
    if not line:
        return None
    if line.startswith("/"):
        parts = line[1:].split()
        name, args = (parts[0], parts[1:]) if parts else ("", [])
        local = local_command(name)
        if local is not None:
            return RunLocal(local, args)
        return Send(Command(name=name, args=args))
    if line.isdecimal() and 1 <= int(line) <= len(suggestions):
        return Send(Action(text=suggestions[int(line) - 1]))
    return Send(Action(text=line))
