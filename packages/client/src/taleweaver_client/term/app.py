"""`taleweaver --inline`: the launcher in the real terminal."""

import asyncio
import sys
from collections.abc import Callable, Coroutine
from typing import Any

from prompt_toolkit.patch_stdout import patch_stdout
from rich.console import Console
from taleweaver_protocol import GameSummary

from ..config import default_settings_store
from ..services import ClientServices, default_services
from .io import RichOut, TermIO
from .launcher import Launcher, PromptUi
from .play import PlaySession
from .theme import Theme

NEEDS_A_TERMINAL = (
    "taleweaver needs a terminal to play; try it in Windows Terminal or any terminal app."
)
EXIT_NO_TERMINAL = 2
EXIT_INTERRUPTED = 130  # the shells' convention for Ctrl+C


def _run(work: Callable[[], Coroutine[Any, Any, int]]) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(NEEDS_A_TERMINAL, file=sys.stderr)
        return EXIT_NO_TERMINAL
    try:
        return asyncio.run(work())
    except KeyboardInterrupt:  # Ctrl+C while nothing was asking: just leave
        return EXIT_INTERRUPTED


def run_client(theme: Theme, services: ClientServices | None = None) -> int:
    """`taleweaver`: the launcher, then play."""
    return _run(lambda: _main(theme, services or default_services()))


def run_sandbox(theme: Theme, services: ClientServices | None = None) -> int:
    """`taleweaver sandbox`: test mode, prepared scenarios to play (admins)."""
    return _run(lambda: _main(theme, services or default_services(), sandbox=True))


def run_login(theme: Theme, server: str | None, services: ClientServices | None = None) -> int:
    """`taleweaver login [server]`: the server and the login only."""
    return _run(lambda: _login(theme, server, services or default_services()))


def _console(theme: Theme) -> RichOut:
    console = Console(
        file=sys.stdout, force_terminal=True, color_system="truecolor" if theme.color else None
    )
    return RichOut(console)


async def _login(theme: Theme, server: str | None, services: ClientServices) -> int:
    with patch_stdout(raw=True):
        out = _console(theme)
        io = TermIO(None, None, out)

        async def no_play(game: GameSummary, command: str = "") -> None:
            return None

        done = await Launcher(services, PromptUi(io), out, theme, no_play).login(server)
    return 0 if done else 1


async def _main(theme: Theme, services: ClientServices, *, sandbox: bool = False) -> int:
    with patch_stdout(raw=True):
        out = _console(theme)
        io = TermIO(None, None, out)
        launcher: Launcher

        async def play(game: GameSummary, command: str = "") -> None:  # the theme by then
            await PlaySession(services, io, launcher.theme).run(game, command)

        launcher = Launcher(
            services,
            PromptUi(io),
            out,
            theme,
            play,
            settings=default_settings_store(),
            sandbox=sandbox,
        )
        await launcher.run()
    return 1 if launcher.failed else 0
