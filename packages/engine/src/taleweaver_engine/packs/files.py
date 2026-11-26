"""A pack as text: what the engine is handed (the server reads it from disk, zip or DB)."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field

MANIFEST_FILE = "pack.yml"
SETTING_FILE = "setting.md"


@dataclass(frozen=True)
class PackFiles:
    manifest: str  # the text of pack.yml
    entries: Mapping[str, str] = field(default_factory=dict)  # file name -> YAML text
    setting: str = ""  # the text of setting.md (the GM's setting guide)


def pack_fingerprint(files: PackFiles) -> str:
    """sha256 over the manifest, the entry files (sorted by name) and the setting."""
    digest = hashlib.sha256()

    def part(text: str) -> None:
        data = text.encode("utf-8")
        digest.update(len(data).to_bytes(8, "big") + data)

    part(files.manifest)
    for name in sorted(files.entries):
        part(name)
        part(files.entries[name])
    part(files.setting)
    return digest.hexdigest()
