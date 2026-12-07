"""docs/parity.md maps every Section 9 feature to the tests that prove it; this keeps the
map honest: every row names tests, and every test it names exists. A Python test is named
`path.py::test_name`; a web test `web/src/....test.tsx::"its name"`."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "docs" / "parity.md"
SPEC = ROOT / "docs" / "superpowers" / "specs" / "2026-11-26-taleweaver-design.md"
REF = re.compile(r"`([\w/.]+\.py)::(test_\w+)`")
WEB_REF = re.compile(r'`(web/[\w/.]+\.test\.tsx?)::"([^"`]+)"`')


def rows(text: str, ref: re.Pattern[str] = REF) -> list[tuple[str, list[tuple[str, str]]]]:
    """The map's table rows as (feature, [(path, test)]); a row naming tests that doesn't
    split into exactly two cells (a stray "|" in the feature, say) fails loudly."""
    found = []
    for number, line in enumerate(text.splitlines(), start=1):
        row = line.strip()  # an indented row is still a row
        if not row.startswith("|"):
            continue
        cells = [c.strip() for c in row.strip("|").split("|")]
        if len(cells) != 2:
            assert not ref.search(line), f"line {number}: a row needs exactly two cells"
            continue
        if cells[0] not in ("Feature", "") and not set(cells[0]) <= {"-"}:
            found.append((cells[0], ref.findall(cells[1])))
    return found


def defines(source: Path, name: str) -> bool:
    """A top-level test function by that name (not one in a comment or a string)."""
    tree = ast.parse(source.read_text(encoding="utf-8"))
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef)
    return any(isinstance(n, kinds) and n.name == name for n in tree.body)


def web_rows(text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    return rows(text, WEB_REF)


def names_web_test(source: Path, name: str) -> bool:
    """A vitest `test("name", ...)` (or `it`) by exactly that name, not commented out."""
    pattern = rf"^\s*(?:test|it)\(\s*\"{re.escape(name)}\"\s*,"
    return re.search(pattern, source.read_text(encoding="utf-8"), flags=re.MULTILINE) is not None


def spec_groups() -> list[str]:
    text = SPEC.read_text(encoding="utf-8")
    section = text.split("## 9. Feature parity checklist", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^- \*\*([^*]+?):?\*\*", section, flags=re.MULTILINE)


def test_every_parity_item_names_tests_that_exist() -> None:
    text = MAP.read_text(encoding="utf-8")
    found = rows(text)
    web = dict(web_rows(text))
    assert len(found) >= 40, "the map lost its rows"
    for feature, refs in found:
        assert refs or web.get(feature), f"{feature}: no tests named"
        for path, name in refs:
            source = ROOT / path
            assert source.is_file(), f"{feature}: {path} doesn't exist"
            assert defines(source, name), f"{feature}: {path}::{name} doesn't exist"
        for path, name in web.get(feature, []):
            source = ROOT / path
            assert source.is_file(), f"{feature}: {path} doesn't exist"
            assert names_web_test(source, name), f'{feature}: {path}::"{name}" doesn\'t exist'
    assert "packages/client" not in text, "the terminal client is gone"


def test_every_section_9_group_has_a_heading() -> None:
    headings = re.findall(r"^## (.+)$", MAP.read_text(encoding="utf-8"), flags=re.MULTILINE)
    groups = spec_groups()
    assert len(groups) >= 14
    for group in groups:
        assert group.rstrip(":") in headings, group


def test_the_parity_parser_refuses_a_broken_row(tmp_path: Path) -> None:
    import pytest

    source = tmp_path / "test_x.py"
    source.write_text("def test_real() -> None: ...\n# def test_commented() -> None: ...\n")
    ok = "| Feature | Tests |\n|---|---|\n| A thing | `x/test_x.py::test_real` |\n"
    assert rows(ok) == [("A thing", [("x/test_x.py", "test_real")])]
    with pytest.raises(AssertionError, match="line 3"):
        rows("| Feature | Tests |\n|---|---|\n| A | thing | `x/test_x.py::test_real` |\n")
    assert defines(source, "test_real") and not defines(source, "test_commented")


def test_the_parity_parser_reads_indented_rows() -> None:
    assert rows("  | A thing | `x/test_x.py::test_real` |\n") == [
        ("A thing", [("x/test_x.py", "test_real")])
    ]


def test_the_parity_parser_reads_web_tests(tmp_path: Path) -> None:
    source = tmp_path / "x.test.tsx"
    source.write_text('test("a real one", () => {});\n// test("a commented one", () => {});\n')
    row = '| A thing | `web/src/x.test.tsx::"a real one"` |\n'
    assert web_rows(row) == [("A thing", [("web/src/x.test.tsx", "a real one")])]
    assert names_web_test(source, "a real one")
    assert not names_web_test(source, "a commented one")
    assert not names_web_test(source, "a real")
