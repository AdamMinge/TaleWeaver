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


def test_nothing_in_the_packages_talks_to_the_api_like_a_client(tmp_path: Path) -> None:
    """The browser is the client: no package may open the API over HTTP or a socket. The
    only HTTP client is the image adapter's (it talks to ComfyUI)."""
    pkg = tmp_path / "taleweaver_server" / "adapters"
    (pkg / "images").mkdir(parents=True)
    (pkg / "bad.py").write_text("import httpx\nfrom websockets.asyncio.client import connect\n")
    (pkg / "images" / "comfyui.py").write_text("import httpx\n")
    found = sorted(violations([tmp_path], RULES))
    assert len(found) == 2, found
    assert "allowed only in taleweaver_server.adapters.images" in found[0]
    assert "allowed only in no module" in found[1]


def test_confinement_allows_the_owner(tmp_path: Path) -> None:
    pkg = tmp_path / "taleweaver_engine"
    pkg.mkdir()
    (pkg / "dice.py").write_text("import random\n")
    assert violations([tmp_path], RULES) == []


MAX_MODULE_LINES = 650


def test_no_source_module_is_over_650_lines() -> None:
    root = Path(__file__).resolve().parent.parent / "packages"
    too_long = {
        str(path.relative_to(root)): lines
        for path in sorted(root.glob("*/src/**/*.py"))
        if "migrations" not in path.parts
        and (lines := len(path.read_text(encoding="utf-8").splitlines())) > MAX_MODULE_LINES
    }
    assert not too_long, f"split these modules (over {MAX_MODULE_LINES} lines): {too_long}"


def test_no_test_module_imports_another() -> None:
    """Shared test code lives in helper modules: a test module never imports another."""
    import ast

    root = Path(__file__).resolve().parent.parent
    found = []
    for path in sorted(
        [*root.glob("tests/test_*.py"), *root.glob("packages/*/tests/**/test_*.py")]
    ):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = (
                [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            found += [
                f"{path.relative_to(root)}: {n}"
                for n in names
                if n.split(".")[-1].startswith("test_")
            ]
    assert not found, "\n".join(found)
