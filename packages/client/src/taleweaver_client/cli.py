"""The `taleweaver` command."""

import argparse
from collections.abc import Sequence

from taleweaver_protocol import PROTOCOL_VERSION

from taleweaver_client import __version__

from .server_check import check_server


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taleweaver", description="Play TaleWeaver.")
    parser.add_argument("--version", action="store_true", help="show versions and exit")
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
    parser.print_help()
    return 0
