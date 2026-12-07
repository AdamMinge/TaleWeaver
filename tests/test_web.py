"""The web client's own checks, run as part of the gate: types, unit tests and the build.

They need `npm ci` in web/ first; the test says so instead of skipping quietly.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
SETUP = "run `npm ci` in web/ first (Node 22)"


def npm(*args: str, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    if shutil.which("npm") is None:
        pytest.fail(f"npm is not installed: {SETUP}")
    if not (WEB / "node_modules").is_dir():
        pytest.fail(f"web/node_modules is missing: {SETUP}")
    return subprocess.run(
        ["npm", "run", *args],
        cwd=WEB,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


@pytest.mark.slow
def test_the_web_client_typechecks() -> None:
    r = npm("typecheck")
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.slow
def test_the_web_client_unit_tests_pass() -> None:
    r = npm("test")
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


@pytest.mark.slow
def test_the_web_client_builds() -> None:
    r = npm("build")
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
    assert (WEB / "dist" / "index.html").is_file()


@pytest.mark.slow
def test_the_web_client_journeys_pass_in_a_browser() -> None:
    """Playwright against tests/web_e2e_server.py: needs the build and Playwright's Chromium
    (`npx playwright install chromium` in web/)."""
    built = npm("build")
    assert built.returncode == 0, built.stdout[-4000:] + built.stderr[-2000:]
    r = npm("e2e")
    out = r.stdout[-6000:] + r.stderr[-2000:]
    if "Executable doesn't exist" in out:
        pytest.fail(
            "Playwright's Chromium is missing: run `npx playwright install chromium` in web/"
        )
    assert r.returncode == 0, out
