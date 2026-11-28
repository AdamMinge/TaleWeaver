"""Helpers for the inline client's tests: a captured story, prompt_toolkit pipes, and a
scripted stand-in for the launcher's questions."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from io import StringIO
from typing import Any

from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output.vt100 import Vt100_Output
from rich.console import Console
from rich.text import Text
from taleweaver_client.term.io import RichOut, TermIO
from taleweaver_client.term.widgets import Option

DOWN, UP, ENTER, ESC = "\x1b[B", "\x1b[A", "\r", "\x1b"
END, CTRL_C, CTRL_D, TAB = "\x1b[F", "\x03", "\x04", "\t"


def story_out(width: int = 80) -> tuple[RichOut, StringIO]:
    buffer = StringIO()
    return RichOut(Console(file=buffer, width=width, color_system=None)), buffer


@contextmanager
def term(rows: int = 24, columns: int = 80) -> Iterator[tuple[TermIO, Any, StringIO, StringIO]]:
    """(io, pipe input, what prompt_toolkit drew, the story printed)."""
    drawn = StringIO()
    output = Vt100_Output(drawn, lambda: Size(rows=rows, columns=columns), term="xterm")
    out, story = story_out(columns)
    with create_pipe_input() as pipe:
        yield TermIO(pipe, output, out), pipe, drawn, story


def plain(option: Option | Text | str) -> str:
    label = option.label if isinstance(option, Option) else option
    return label.plain if isinstance(label, Text) else str(label)


class ScriptedUi:
    """Answers the launcher's questions from a script, in order; an exhausted script answers
    None (like Esc), which ends the launcher."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[str, str, list[str]]] = []

    def _next(self) -> Any:
        return self.answers.pop(0) if self.answers else None

    async def choose(
        self,
        title: str,
        options: Sequence[Option],
        *,
        keys: Any = None,
        start: int = 0,
        hint: str = "",
    ) -> tuple[str, int] | None:
        self.asked.append(("choose", title, [plain(o) for o in options]))
        return self._next()  # type: ignore[no-any-return]

    async def ask_line(self, label: str, *, secret: bool = False, default: str = "") -> str | None:
        self.asked.append(("ask", label, [default]))
        return self._next()  # type: ignore[no-any-return]

    async def confirm(self, question: str) -> bool:
        self.asked.append(("confirm", question, []))
        return bool(self._next())

    def titles(self) -> list[str]:
        return [title for _, title, _ in self.asked]
