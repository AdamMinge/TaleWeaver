"""The real uv installs the client from the index the server serves."""

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from api_helpers import memory_app
from client_server_helpers import serving

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.slow


def uv(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # checked by each caller, with uv's own output in the message
        ["uv", *args], check=False, cwd=cwd, capture_output=True, text=True, timeout=300
    )


async def test_uv_installs_the_client_from_the_index(tmp_path: Path) -> None:
    wheels = tmp_path / "wheels"
    for package in ("taleweaver-protocol", "taleweaver"):
        built = await asyncio.to_thread(
            uv, "build", "--wheel", "--package", package, "--out-dir", str(wheels)
        )
        assert built.returncode == 0, built.stderr[-2000:]
    venv = tmp_path / "venv"
    made = await asyncio.to_thread(uv, "venv", str(venv), "--python", sys.executable)
    assert made.returncode == 0, made.stderr[-2000:]
    python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    m = memory_app(client_wheels_dir=str(wheels))
    async with serving(m.app) as base:
        resolved = await asyncio.to_thread(
            uv,
            "pip",
            "install",
            "--dry-run",
            "--no-deps",
            "--python",
            str(python),
            "--index",
            f"{base}/client/simple/",
            "taleweaver",
            "taleweaver-protocol",
            cwd=tmp_path,
        )
    assert resolved.returncode == 0, resolved.stderr[-2000:]
    shown = resolved.stdout + resolved.stderr
    assert "taleweaver==0.1.0" in shown and "taleweaver-protocol==0.1.0" in shown


async def test_uv_never_takes_our_packages_from_another_index(tmp_path: Path) -> None:
    """A server with no wheels in front of an index that has them (as PyPI might): uv
    must stop at ours, not install the look-alike."""
    wheels = tmp_path / "wheels"
    built = await asyncio.to_thread(
        uv, "build", "--wheel", "--package", "taleweaver-protocol", "--out-dir", str(wheels)
    )
    assert built.returncode == 0, built.stderr[-2000:]
    venv = tmp_path / "venv"
    made = await asyncio.to_thread(uv, "venv", str(venv), "--python", sys.executable)
    assert made.returncode == 0, made.stderr[-2000:]
    python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    ours, other = memory_app(client_wheels_dir=""), memory_app(client_wheels_dir=str(wheels))
    async with serving(ours.app) as first, serving(other.app) as second:
        resolved = await asyncio.to_thread(
            uv,
            "pip",
            "install",
            "--dry-run",
            "--no-deps",
            "--python",
            str(python),
            "--index",
            f"{first}/client/simple/",
            "--index",
            f"{second}/client/simple/",
            "taleweaver-protocol",
            cwd=tmp_path,
        )
    assert resolved.returncode != 0, resolved.stdout + resolved.stderr
