from pathlib import Path

import pytest
from taleweaver_server.adapters.packs.files import read_pack_dir


def test_reads_manifest_entries_and_setting_only(tmp_path: Path) -> None:
    (tmp_path / "pack.yml").write_text("id: p\n")
    (tmp_path / "b.yaml").write_text("- b\n")
    (tmp_path / "a.yaml").write_text("- a\n")
    (tmp_path / "setting.md").write_text("# World\n")
    (tmp_path / "notes.txt").write_text("ignored")
    (tmp_path / "config.yml").write_text("api_key: SECRET")
    files = read_pack_dir(tmp_path)
    assert files.manifest == "id: p\n"
    assert list(files.entries) == ["a.yaml", "b.yaml"]
    assert files.setting == "# World\n"


def test_setting_is_optional(tmp_path: Path) -> None:
    (tmp_path / "pack.yml").write_text("id: p\n")
    assert read_pack_dir(tmp_path).setting == ""


def test_missing_manifest(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match=r"pack\.yml"):
        read_pack_dir(tmp_path)
