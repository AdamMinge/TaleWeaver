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

    async def options(self, defaults: Any) -> Any:
        self.asked.append(("options", "Options", []))
        answer = self._next()
        return defaults if answer == "defaults" else answer

    def titles(self) -> list[str]:
        return [title for _, title, _ in self.asked]


class FakePrompt:
    """The play prompt, minus the terminal: lines come from a queue; what play asks it to
    show is recorded."""

    def __init__(self, io: object = None, theme: object = None) -> None:
        import asyncio

        self.lines: asyncio.Queue[str | None] = asyncio.Queue()
        self.test_mode = False
        self.status: Any = None
        self.extra = ""
        self.pending: str | None = None
        self.live = ""
        self.live_shown: list[str] = []  # every live text, as it grew
        self.cleared = 0
        self.commands: list[tuple[str, str]] = []
        from taleweaver_client.term.panel import TabPanel

        self.panel = TabPanel()
        self.on_fetch: Any = None
        self.interrupted = 0
        self.catalog: Any = None

    async def ask(self) -> str | None:
        return await self.lines.get()

    def local_rows(self) -> list[tuple[str, str]]:
        from taleweaver_client.commands import local_help

        return local_help(test_mode=self.test_mode)

    def interrupt(self) -> None:
        from taleweaver_client.term.prompt import INTERRUPTED

        self.interrupted += 1
        self.lines.put_nowait(INTERRUPTED)

    def set_status(self, status: Any, extra: str = "") -> None:
        self.status, self.extra = status, extra

    def live_start(self, action: str) -> None:
        self.pending, self.live = action, ""

    def live_feed(self, text: str) -> None:
        self.live += text
        self.live_shown.append(self.live)

    def live_clear(self) -> None:
        if self.pending is not None or self.live:
            self.cleared += 1
        self.pending, self.live = None, ""

    def set_commands(self, rows: Sequence[tuple[str, str]]) -> None:
        self.commands = list(rows)

    def set_catalog(self, catalog: Any) -> None:
        self.catalog = catalog

    def invalidate(self) -> None:
        pass


async def until(condition: Any, what: str = "", tries: int = 400) -> None:
    import asyncio

    for _ in range(tries):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError(f"timed out waiting for {what or condition}")


class FakeScreen:
    """A screen in play's tests: it runs until the test closes it with a result."""

    def __init__(self, kind: str, view: Any, send: Any = None) -> None:
        self.kind, self.view, self.send = kind, view, send
        self.views = [view]
        self.errors: list[str] = []
        self.waiting_text = ""
        self.waiting = False
        self.ended = ""
        self.resynced = 0
        self.running = False
        self._done: Any = None
        self.status_line: Any = None

    async def run(self) -> Any:
        import asyncio

        self.running = True
        self._done = asyncio.get_running_loop().create_future()
        try:
            return await self._done
        finally:
            self.running = False

    def close(self, result: Any = None) -> None:
        if self._done is not None and not self._done.done():
            self._done.set_result(result)

    def update_view(self, view: Any) -> None:
        self.view = view
        self.views.append(view)
        self.waiting = False

    def show_error(self, text: str) -> None:
        self.errors.append(text)
        self.waiting = False

    def set_waiting(self, text: str) -> None:
        self.waiting, self.waiting_text = True, text

    def end(self, text: str) -> None:
        self.ended = text

    def resync(self) -> None:
        self.resynced += 1


class FakeScreens:
    """Makes FakeScreens and remembers them, newest last."""

    def __init__(self) -> None:
        self.made: list[FakeScreen] = []

    def _make(self, kind: str, view: Any, send: Any = None) -> FakeScreen:
        screen = FakeScreen(kind, view, send)
        self.made.append(screen)
        return screen

    def camp(self, view: Any) -> FakeScreen:
        return self._make("camp", view)

    def loot(self, view: Any) -> FakeScreen:
        return self._make("loot", view)

    def fight(self, view: Any, pick: Any) -> FakeScreen:
        return self._make("fight", view, pick)

    def shop(self, view: Any, send: Any) -> FakeScreen:
        return self._make("shop", view, send)

    def gear(self, view: Any, send: Any) -> FakeScreen:
        return self._make("gear", view, send)

    def levelup(self, view: Any, send: Any) -> FakeScreen:
        return self._make("levelup", view, send)

    def last(self, kind: str) -> FakeScreen:
        return next(s for s in reversed(self.made) if s.kind == kind)
