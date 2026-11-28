"""The `taleweaver` command."""

import argparse
import os
from collections.abc import Sequence

from taleweaver_protocol import PROTOCOL_VERSION

from taleweaver_client import __version__

from .server_check import check_server
from .term.theme import Theme, choose_theme


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taleweaver", description="Play TaleWeaver.")
    parser.add_argument("--version", action="store_true", help="show versions and exit")
    parser.add_argument("--inline", action="store_true", help="play in the terminal (preview)")
    parser.add_argument("--theme", choices=("dark", "light"), help="colours for the terminal")
    parser.add_argument("--no-color", action="store_true", help="no colours at all")
    commands = parser.add_subparsers(dest="command")
    ping = commands.add_parser("ping", help="check that a server is reachable and compatible")
    ping.add_argument("url", help="the server, e.g. tw.example.com")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.version:
        print(f"taleweaver {__version__} (protocol {PROTOCOL_VERSION})")
        return 0
    if args.command == "ping":
        result = check_server(args.url)
        print(result.message)
        return 0 if result.ok else 1
    if args.inline:
        return run_inline(choose_theme(args.theme, args.no_color, os.environ))
    run_app()
    return 0


def run_inline(theme: Theme) -> int:
    from .term.app import run_inline as run  # noqa: PLC0415 - only play needs prompt_toolkit

    return run(theme)


def run_app() -> None:
    from .services import default_services  # noqa: PLC0415 - only the app needs Textual
    from .ui.app import TaleWeaverApp  # noqa: PLC0415

    TaleWeaverApp(default_services()).run()
