"""The inline client is the only one: nothing imports Textual any more."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_nothing_imports_textual() -> None:
    found = []
    for path in [
        *ROOT.glob("packages/*/src/**/*.py"),
        *ROOT.glob("packages/*/tests/**/*.py"),
        *ROOT.glob("tests/**/*.py"),
    ]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom) and node.level == 0
                else []
            )
            if any(n == "textual" or n.startswith("textual.") for n in names):
                found.append(str(path.relative_to(ROOT)))
    assert found == []
    assert "textual" not in (ROOT / "packages/client/pyproject.toml").read_text()
