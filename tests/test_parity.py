"""docs/parity.md maps every Section 9 feature to the tests that prove it; this keeps the
map honest: every row names tests, and every test it names exists."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "docs" / "parity.md"
SPEC = ROOT / "docs" / "superpowers" / "specs" / "2026-11-26-taleweaver-design.md"
REF = re.compile(r"`([\w/.]+\.py)::(test_\w+)`")


def rows() -> list[tuple[str, list[tuple[str, str]]]]:
    found = []
    for line in MAP.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 2 and cells[0] not in ("Feature", "") and not set(cells[0]) <= {"-"}:
            found.append((cells[0], REF.findall(cells[1])))
    return found


def spec_groups() -> list[str]:
    text = SPEC.read_text(encoding="utf-8")
    section = text.split("## 9. Feature parity checklist", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^- \*\*([^*]+?):?\*\*", section, flags=re.MULTILINE)


def test_every_parity_item_names_tests_that_exist() -> None:
    found = rows()
    assert len(found) >= 40, "the map lost its rows"
    for feature, refs in found:
        assert refs, f"{feature}: no tests named"
        for path, name in refs:
            source = ROOT / path
            assert source.is_file(), f"{feature}: {path} doesn't exist"
            assert re.search(rf"def {name}\(", source.read_text(encoding="utf-8")), (
                f"{feature}: {path}::{name} doesn't exist"
            )


def test_every_section_9_group_has_a_heading() -> None:
    headings = re.findall(r"^## (.+)$", MAP.read_text(encoding="utf-8"), flags=re.MULTILINE)
    groups = spec_groups()
    assert len(groups) >= 14
    for group in groups:
        assert group.rstrip(":") in headings, group
