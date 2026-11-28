"""Where the inline client reads keys and prints the story: prompt_toolkit's input and
output (None: the real terminal), and the Rich console the story goes to."""

from dataclasses import dataclass
from typing import Protocol

from prompt_toolkit.input import Input
from prompt_toolkit.output import Output
from rich.console import Console, RenderableType


class Out(Protocol):
    def print(self, renderable: RenderableType) -> None: ...
    def width(self) -> int: ...
    def clear(self) -> None: ...


class RichOut:
    def __init__(self, console: Console) -> None:
        self.console = console

    def print(self, renderable: RenderableType) -> None:
        self.console.print(renderable, highlight=False)

    def width(self) -> int:
        return self.console.width

    def clear(self) -> None:
        self.console.clear()


@dataclass(frozen=True)
class TermIO:
    input: Input | None
    output: Output | None
    out: Out
