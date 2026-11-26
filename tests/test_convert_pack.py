from pathlib import Path

import pytest
from convert_infinityroll_pack import convert  # tools/ is on pytest's pythonpath


def make_source(root: Path) -> Path:
    src = root / "src"
    src.mkdir()
    (src / "pack.yml").write_text("id: p\nname: P\nversion: 1\ncurrency: crowns\n")
    (src / "skills.yaml").write_text("- {kind: skill, id: s, attribute: wits}\n")
    (src / "setting.md").write_text("# P\n")
    (src / "config.yml").write_text("api_key: SECRET\n")  # must never be read or copied
    return src


def test_convert_copies_only_pack_files(tmp_path: Path) -> None:
    convert(make_source(tmp_path), tmp_path / "out")
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == ["pack.yml", "setting.md", "skills.yaml"]
    assert (out / "pack.yml").read_text() == (
        "schema_version: 1\nid: p\nname: P\nversion: 1\ncurrency: crowns\n"
    )
    assert (out / "skills.yaml").read_bytes() == (tmp_path / "src" / "skills.yaml").read_bytes()


def test_convert_refuses_non_empty_destination(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("x")
    with pytest.raises(SystemExit, match="not empty"):
        convert(make_source(tmp_path), out)
