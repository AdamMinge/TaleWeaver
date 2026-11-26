"""Convert an InfinityRoll content pack into TaleWeaver's pack format.

    uv run python tools/convert_infinityroll_pack.py SRC_PACK_DIR DEST_DIR

Opens only pack.yml, *.yaml and setting.md in SRC (never anything else: InfinityRoll
folders can hold config files with real API keys). The manifest gains `schema_version: 1`;
entry files and the setting guide are copied byte for byte. The result is then resolved
with the engine and every problem printed.
"""

import shutil
import sys
from pathlib import Path

import yaml
from taleweaver_engine.packs import (
    MANIFEST_FILE,
    SETTING_FILE,
    PackError,
    parse_pack,
    resolve_pack,
)
from taleweaver_server.adapters.packs.files import read_pack_dir

SCHEMA_LINE = "schema_version: 1\n"


def convert(src: Path, dest: Path) -> None:
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"{dest} is not empty; refusing to overwrite it")
    manifest_text = (src / MANIFEST_FILE).read_text(encoding="utf-8")
    manifest = yaml.safe_load(manifest_text)
    if not isinstance(manifest, dict) or "schema_version" in manifest:
        raise SystemExit(f"{src / MANIFEST_FILE}: not an InfinityRoll pack manifest")
    dest.mkdir(parents=True, exist_ok=True)
    (dest / MANIFEST_FILE).write_text(SCHEMA_LINE + manifest_text, encoding="utf-8")
    for entry_file in sorted(src.glob("*.yaml")):
        shutil.copyfile(entry_file, dest / entry_file.name)
    if (src / SETTING_FILE).is_file():
        shutil.copyfile(src / SETTING_FILE, dest / SETTING_FILE)


def main(argv: list[str]) -> int:
    if len(argv) != 2:  # noqa: PLR2004 - SRC and DEST
        print(__doc__, file=sys.stderr)
        return 2
    src, dest = Path(argv[0]), Path(argv[1])
    convert(src, dest)
    try:
        parsed = parse_pack(read_pack_dir(dest))
        resolved = resolve_pack(parsed.manifest.id, {parsed.manifest.id: parsed})
    except PackError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"ok: {parsed.manifest.id} ({len(resolved.registry)} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
