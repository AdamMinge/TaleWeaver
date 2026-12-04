"""The `taleweaver` command: the game in your terminal, plus a few subcommands."""

import argparse
import asyncio
import contextlib
import os
from collections.abc import Sequence

from taleweaver_protocol import PROTOCOL_VERSION

from taleweaver_client import __version__

from .api import ApiClient, ApiError
from .config import Credentials, default_settings_store, default_store
from .server_check import check_server
from .term.theme import Theme, choose_theme

LOGGED_OUT = "Logged out."


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="taleweaver", description="Play TaleWeaver.")
    parser.add_argument("--version", action="store_true", help="show versions and exit")
    parser.add_argument("--theme", choices=("dark", "light"), help="colours for this run")
    parser.add_argument("--no-color", action="store_true", help="no colours at all")
    commands = parser.add_subparsers(dest="command")
    ping = commands.add_parser("ping", help="check that a server is reachable and compatible")
    ping.add_argument("url", help="the server, e.g. tw.example.com")
    login = commands.add_parser("login", help="log in (again), or switch to another server")
    login.add_argument("server", nargs="?", help="the server to use from now on")
    commands.add_parser("logout", help="forget this computer's login")
    commands.add_parser("update", help="install the client this server offers")
    commands.add_parser("sandbox", help="test mode: play prepared scenarios (admins)")
    return parser


def saved_theme() -> str | None:
    return default_settings_store().load().theme


def revoke(creds: Credentials) -> None:
    """Tell the server the token is done with (best effort: it is forgotten here anyway)."""

    async def call() -> None:
        async with ApiClient(creds.server_url, creds.token) as api:
            with contextlib.suppress(ApiError):
                await api.logout()

    asyncio.run(call())


def logout() -> int:
    """Forget the token here first, then tell the server (a slow server can be given up on
    with Ctrl+C: the login is gone from this computer either way)."""
    store = default_store()
    creds = store.load()
    if creds is not None and creds.token:
        store.forget_token()
        with contextlib.suppress(KeyboardInterrupt):
            revoke(creds)
    print(LOGGED_OUT)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.version:
        print(f"taleweaver {__version__} (protocol {PROTOCOL_VERSION})")
        return 0
    if args.command == "ping":
        result = check_server(args.url)
        print(result.message)
        return 0 if result.ok else 1
    if args.command == "logout":
        return logout()
    if args.command == "update":
        return run_update()
    theme = choose_theme(args.theme or saved_theme(), args.no_color, os.environ)
    themed = {  # the commands that open the terminal UI
        "login": lambda: run_login(theme, args.server),
        "sandbox": lambda: run_sandbox(theme),
    }
    return themed.get(args.command, lambda: run_client(theme))()


def run_update() -> int:
    from .update import update  # noqa: PLC0415

    return update(default_store())


def run_client(theme: Theme) -> int:
    from .term.app import run_client as run  # noqa: PLC0415 - only play needs prompt_toolkit

    return run(theme)


def run_sandbox(theme: Theme) -> int:
    from .term.app import run_sandbox as run  # noqa: PLC0415

    return run(theme)


def run_login(theme: Theme, server: str | None) -> int:
    from .term.app import run_login as run  # noqa: PLC0415

    return run(theme, server)
