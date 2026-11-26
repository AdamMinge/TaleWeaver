import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(*cmd: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=False)


def test_ruff_lint_is_clean() -> None:
    r = run("ruff", "check")
    assert r.returncode == 0, r.stdout


def test_ruff_format_is_clean() -> None:
    r = run("ruff", "format", "--check")
    assert r.returncode == 0, r.stdout


@pytest.mark.slow
def test_mypy_strict_is_clean() -> None:
    r = run("mypy")
    assert r.returncode == 0, r.stdout
