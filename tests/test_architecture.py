import subprocess
from pathlib import Path

from confinement import RULES, violations  # importable via pytest's pythonpath = ["tests"]

ROOT = Path(__file__).resolve().parents[1]
SRC = sorted(ROOT.glob("packages/*/src"))


def test_import_contracts_hold() -> None:
    r = subprocess.run(["lint-imports"], cwd=ROOT, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stdout + r.stderr


def test_project_respects_confinement() -> None:
    assert violations(SRC, RULES) == []


def test_confinement_catches_a_planted_import(tmp_path: Path) -> None:
    pkg = tmp_path / "taleweaver_server" / "domain"
    pkg.mkdir(parents=True)
    (pkg / "bad.py").write_text("from sqlalchemy import select\nimport random\n")
    found = violations([tmp_path], RULES)
    assert len(found) == 2
    assert any("taleweaver_server.domain.bad imports sqlalchemy" in v for v in found)


def test_confinement_allows_the_owner(tmp_path: Path) -> None:
    pkg = tmp_path / "taleweaver_engine"
    pkg.mkdir()
    (pkg / "dice.py").write_text("import random\n")
    assert violations([tmp_path], RULES) == []
