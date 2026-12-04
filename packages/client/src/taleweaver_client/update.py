"""`taleweaver update`: reinstall the client from the saved server's index, with uv (the
server offers the client that was released with it)."""

import shutil
import subprocess
import sys
from collections.abc import Callable
from typing import Any

from .config import CredentialStore
from .server_check import normalize_server_url

LOG_IN_FIRST = "Log in first: taleweaver login <server>."
UP_TO_DATE = "TaleWeaver is up to date."
WINDOWS = "Windows can't replace a running program: close TaleWeaver, then run:"


def update(
    store: CredentialStore,
    *,
    run: Callable[..., Any] = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
    say: Callable[[str], None] = print,
    windows: bool = sys.platform == "win32",
) -> int:
    creds = store.load()
    if creds is None:
        say(LOG_IN_FIRST)
        return 1
    server = normalize_server_url(creds.server_url)
    tail = [
        "tool",
        "install",
        "--reinstall",
        "taleweaver",
        "--index",
        f"{server}/client/simple/",
    ]
    command = " ".join(["uv", *tail])
    uv = which("uv")
    if windows:
        say(WINDOWS)
        say(command)
        return 0
    if uv is None:
        say("uv isn't installed (https://docs.astral.sh/uv/). With it, run:")
        say(command)
        return 1
    done = run([uv, *tail], check=False)  # an argument list: no shell, nothing to quote
    if done.returncode != 0:
        say(f"The update didn't finish (uv exited with {done.returncode}).")
        return int(done.returncode)
    say(UP_TO_DATE)
    return 0
