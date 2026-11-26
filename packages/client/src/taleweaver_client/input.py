"""What a typed line means: a message for the server, or something the client does itself."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from taleweaver_protocol import Action, Command

QUIT_WORDS = frozenset({"q", "quit"})


@dataclass(frozen=True)
class Send:
    message: Action | Command


@dataclass(frozen=True)
class Local:
    name: Literal["quit"]


def parse_input(text: str, suggestions: Sequence[str]) -> Send | Local | None:
    """None for an empty line; '/q' leaves; '/name args' is a command; a number picks a
    shown suggestion; anything else is what the player does."""
    line = text.strip()
    if not line:
        return None
    if line.startswith("/"):
        parts = line[1:].split()
        name, args = (parts[0], parts[1:]) if parts else ("", [])
        if name.lower() in QUIT_WORDS:
            return Local("quit")
        return Send(Command(name=name, args=args))
    if line.isdecimal() and 1 <= int(line) <= len(suggestions):
        return Send(Action(text=suggestions[int(line) - 1]))
    return Send(Action(text=line))
