"""Parse one pack's texts into a manifest and entries, collecting every problem."""

from dataclasses import dataclass
from typing import Any

import yaml
from pydantic import ValidationError

from ..content import ContentEntry, parse_entry
from .files import MANIFEST_FILE, SETTING_FILE, PackFiles
from .manifest import PackManifest

SETTING_CAP = 6000


class PackError(Exception):
    """A pack can't be used; `errors` lists every problem, one line each."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = list(errors)
        super().__init__("\n".join(self.errors))

    def __str__(self) -> str:
        return "\n".join(self.errors)


@dataclass(frozen=True)
class ParsedPack:
    manifest: PackManifest
    entries: list[tuple[ContentEntry, str]]  # each entry with the file it came from
    setting: str


def format_validation_error(e: ValidationError) -> str:
    """'loc: message' per problem, joined with '; '."""
    parts = []
    for err in e.errors(include_url=False):
        loc = ".".join(str(p) for p in err["loc"])
        parts.append(f"{loc}: {err['msg']}" if loc else err["msg"])
    return "; ".join(parts)


def _yaml(text: str) -> Any:
    return yaml.safe_load(text)


def _manifest(text: str, errors: list[str]) -> PackManifest | None:
    try:
        data = _yaml(text)
    except yaml.YAMLError as e:
        errors.append(f"{MANIFEST_FILE}: YAML syntax error: {' '.join(str(e).split())}")
        return None
    try:
        return PackManifest.model_validate(data)
    except ValidationError as e:
        for err in e.errors(include_url=False):
            loc = ".".join(str(p) for p in err["loc"])
            errors.append(f"{MANIFEST_FILE}: {loc}: {err['msg']}")
        return None


def parse_manifest(text: str) -> PackManifest:
    """Only the manifest (cheap: no entry files); raises PackError on a bad one."""
    errors: list[str] = []
    manifest = _manifest(text, errors)
    if manifest is None:
        raise PackError(errors)
    return manifest


def _entries(
    name: str, text: str, seen: dict[tuple[str, str], str], errors: list[str]
) -> list[tuple[ContentEntry, str]]:
    try:
        data = _yaml(text)
    except yaml.YAMLError as e:
        errors.append(f"{name}: #0: YAML syntax error: {' '.join(str(e).split())}")
        return []
    if data is None:
        return []
    if not isinstance(data, list):
        errors.append(f"{name}: #0: expected a list of entries, got {type(data).__name__}")
        return []
    out: list[tuple[ContentEntry, str]] = []
    for i, raw in enumerate(data):
        label = str(raw["id"]) if isinstance(raw, dict) and raw.get("id") else f"#{i}"
        if not isinstance(raw, dict):
            errors.append(f"{name}: {label}: entry must be a mapping")
            continue
        try:
            entry = parse_entry(raw)
        except ValidationError as e:
            errors.append(f"{name}: {label}: {format_validation_error(e)}")
            continue
        except ValueError as e:
            errors.append(f"{name}: {label}: {e}")
            continue
        key = (entry.kind, entry.id)
        if key in seen:
            errors.append(
                f"{name}: {entry.id}: duplicate {entry.kind} id (first defined in {seen[key]})"
            )
            continue
        seen[key] = name
        out.append((entry, name))
    return out


def parse_pack_partial(files: PackFiles) -> tuple[ParsedPack | None, list[str]]:
    """What parsed (None when the manifest didn't), and every problem found on the way."""
    errors: list[str] = []
    manifest = _manifest(files.manifest, errors)
    seen: dict[tuple[str, str], str] = {}
    entries: list[tuple[ContentEntry, str]] = []
    for name in sorted(files.entries):
        entries += _entries(name, files.entries[name], seen, errors)
    if len(files.setting) > SETTING_CAP:
        errors.append(f"{SETTING_FILE}: longer than {SETTING_CAP} characters")
    if manifest is None:
        return None, errors
    return ParsedPack(manifest, entries, files.setting.strip()), errors


def parse_pack(files: PackFiles) -> ParsedPack:
    """The pack's manifest, entries and setting; raises PackError listing every problem."""
    parsed, errors = parse_pack_partial(files)
    if errors or parsed is None:
        raise PackError(errors)
    return parsed
