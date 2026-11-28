"""`taleweaver --inline`: the launcher in the real terminal."""

import asyncio
import contextlib
import sys

from prompt_toolkit.patch_stdout import patch_stdout
from rich.console import Console
from rich.text import Text
from taleweaver_protocol import GameSummary

from ..services import ClientServices, default_services
from .io import RichOut, TermIO
from .launcher import Launcher, PromptUi
from .theme import Theme

NEEDS_A_TERMINAL = (
    "taleweaver needs a terminal to play; try it in Windows Terminal or any terminal app."
)
EXIT_NO_TERMINAL = 2


def run_inline(theme: Theme, services: ClientServices | None = None) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(NEEDS_A_TERMINAL, file=sys.stderr)
        return EXIT_NO_TERMINAL
    asyncio.run(_main(theme, services or default_services()))
    return 0


async def _main(theme: Theme, services: ClientServices) -> None:
    with patch_stdout(raw=True):
        console = Console(
            file=sys.stdout,
            force_terminal=True,
            color_system="truecolor" if theme.color else None,
        )
        out = RichOut(console)
        io = TermIO(None, None, out)

        async def play(game: GameSummary) -> None:  # the play screen comes in the next task
            out.print(Text(f"Playing “{game.title}” comes in the next update.", style="dim"))

        with contextlib.suppress(KeyboardInterrupt):
            await Launcher(services, PromptUi(io), out, theme, play).run()
