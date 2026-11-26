"""Read a pack folder into the engine's PackFiles (only pack.yml, *.yaml and setting.md)."""

from pathlib import Path

from taleweaver_engine.packs import MANIFEST_FILE, SETTING_FILE, PackFiles

BUILTIN_PACKS_DIR = Path(__file__).resolve().parents[2] / "builtin_packs"


def read_pack_dir(path: Path) -> PackFiles:
    manifest = path / MANIFEST_FILE
    if not manifest.is_file():
        raise FileNotFoundError(f"{manifest}: no {MANIFEST_FILE} in this pack folder")
    setting = path / SETTING_FILE
    return PackFiles(
        manifest=manifest.read_text(encoding="utf-8"),
        entries={f.name: f.read_text(encoding="utf-8") for f in sorted(path.glob("*.yaml"))},
        setting=setting.read_text(encoding="utf-8") if setting.is_file() else "",
    )
