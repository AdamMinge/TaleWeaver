"""Packs in the admin panel: an uploaded zip (untrusted, read in memory) becomes a draft
with its validation report; publishing re-validates; any version exports as a zip."""

import asyncio
import io
import json
import stat
import zipfile
import zlib
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from taleweaver_engine.content import ContentEntry
from taleweaver_engine.packs import (
    MANIFEST_FILE,
    SETTING_FILE,
    PackError,
    PackFiles,
    load_pack,
    pack_fingerprint,
    parse_manifest,
    parse_pack_partial,
)

from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import PackFilesModel, PackVersion, User
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory

from .admin import audit, require_admin
from .packs import published_chain
from .settings import DEFAULT_PACK_KEY, LiveSettings

MB = 1024 * 1024
MAX_UPLOAD = 5 * MB
MAX_UNPACKED = 20 * MB
MAX_FILES = 400
ENTRY_SUFFIXES = (".yaml", ".yml")
SAME_AS_LATEST = "These files are already the latest published version."
ONLY_DRAFTS = "Only a draft can be published or discarded."
DUMP_CAP = 2000


class PackUploadError(DomainError):
    """An uploaded zip that can't be read as a pack; the message is one sentence."""


# --- reading an untrusted zip ----------------------------------------------------------


def _check_name(info: zipfile.ZipInfo) -> None:
    name = info.filename
    if (
        name.startswith("/")
        or "\\" in name
        or ".." in name.split("/")
        or stat.S_ISLNK(info.external_attr >> 16)
    ):
        raise PackUploadError(f"The name {name[:60]!r} isn't allowed in a pack.")


def _os_extra(name: str) -> bool:
    """What macOS's Finder adds to a zip: never read, never part of the pack."""
    parts = name.split("/")
    return parts[0] == "__MACOSX" or parts[-1] == ".DS_Store" or parts[-1].startswith("._")


def _files_of(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """The zip's files after the size, count, name and layout checks."""
    infos = [i for i in archive.infolist() if not i.is_dir() and not _os_extra(i.filename)]
    if len(infos) > MAX_FILES:
        raise PackUploadError(f"The zip has too many files (more than {MAX_FILES}).")
    if sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise PackUploadError("The zip is too large unpacked (more than 20 MB).")
    for info in infos:
        _check_name(info)
    folders = {i.filename.split("/")[0] for i in infos if "/" in i.filename}
    if (
        any(i.filename.count("/") > 1 for i in infos)
        or len(folders) > 1
        or (folders and any("/" not in i.filename for i in infos))
    ):
        raise PackUploadError("A pack's files must sit at the zip's root or in one folder.")
    return infos


def _text_of(archive: zipfile.ZipFile, info: zipfile.ZipInfo, name: str) -> str:
    if not (name in (MANIFEST_FILE, SETTING_FILE) or name.endswith(ENTRY_SUFFIXES)):
        raise PackUploadError(f"{name[:60]!r} isn't a pack file (pack.yml, setting.md, *.yaml).")
    unreadable = PackUploadError(f"{name[:60]!r} can't be read from the zip.")
    try:
        with archive.open(info) as member:
            # A sized read bounds the decompressor: a header that lies about the size
            # can't make it inflate more than one byte past what it declared.
            data = member.read(info.file_size + 1)
    except (
        zipfile.BadZipFile,
        zlib.error,
        RuntimeError,
        NotImplementedError,
        EOFError,
        OSError,
        ValueError,
    ):  # corrupt, encrypted, or an unknown compression
        raise unreadable from None
    if len(data) > info.file_size:
        raise unreadable
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise PackUploadError(f"{name[:60]!r} isn't UTF-8 text.") from None
    if "\x00" in text:
        raise PackUploadError(f"{name[:60]!r} has a NUL character.")
    return text


def read_zip(data: bytes) -> PackFiles:
    """A pack's files from a zip: pack.yml, setting.md and *.yaml, at the root or inside
    one folder. Nothing is written to disk."""
    if len(data) > MAX_UPLOAD:
        raise PackUploadError("The zip is too large (more than 5 MB).")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise PackUploadError("That file isn't a zip.") from None
    manifest, setting, entries = None, "", {}
    for info in _files_of(archive):
        name = info.filename.rsplit("/", 1)[-1]
        text = _text_of(archive, info, name)
        if name == MANIFEST_FILE:
            manifest = text
        elif name == SETTING_FILE:
            setting = text
        else:
            entries[name] = text
    if manifest is None:
        raise PackUploadError("The zip has no pack.yml.")
    return PackFiles(manifest=manifest, entries=entries, setting=setting)


def write_zip(files: PackFiles) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(MANIFEST_FILE, files.manifest)
        for name in sorted(files.entries):
            z.writestr(name, files.entries[name])
        if files.setting:
            z.writestr(SETTING_FILE, files.setting)
    return buffer.getvalue()


# --- drafts and the report ---------------------------------------------------------------


@dataclass(frozen=True)
class UploadReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    version: PackVersion | None = None
    counts: Mapping[str, int] = field(default_factory=dict)
    extends: list[str] = field(default_factory=list)
    checksum: str = ""


def _with(files: PackFiles, ancestors: Mapping[str, PackVersion]) -> dict[str, PackFiles]:
    """The files to resolve: the ancestors', then these under their own id (last, so a pack
    that names itself among its ancestors is checked as uploaded, not as published)."""
    resolving = {i: v.files.to_pack_files() for i, v in ancestors.items()}
    resolving[parse_manifest(files.manifest).id] = files
    return resolving


async def _validate(uow: UnitOfWork, files: PackFiles) -> tuple[list[str], dict[str, int]]:
    """(the engine's errors, entry counts by kind) against today's published ancestors."""
    manifest = parse_manifest(files.manifest)
    ancestors = await published_chain(uow, manifest.extends)
    try:
        resolved = await asyncio.to_thread(load_pack, manifest.id, _with(files, ancestors))
    except PackError as e:
        return e.errors, {}
    return [], dict(Counter(e.kind for e in resolved.registry.entries()))


class UploadPack:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, data: bytes) -> UploadReport:
        require_admin(admin)
        files = read_zip(data)
        try:
            manifest = parse_manifest(files.manifest)
        except PackError as e:
            return UploadReport(ok=False, errors=e.errors)
        checksum = pack_fingerprint(files)
        async with self._uow_factory() as uow:
            await uow.lock_pack(manifest.id)
            latest = await uow.packs.latest_published(manifest.id)
            if latest is not None and latest.builtin:
                raise DomainError(
                    f"{manifest.id} is a built-in pack: upload yours under a new id that "
                    "extends it."
                )
            if latest is not None and latest.checksum == checksum:
                raise DomainError(SAME_AS_LATEST)
            errors, counts = await _validate(uow, files)
            if errors:
                return UploadReport(ok=False, errors=errors, checksum=checksum)
            draft = PackVersion(
                id=uuid4(),
                pack_id=manifest.id,
                revision=await uow.packs.next_revision(manifest.id),
                manifest_version=manifest.version,
                name=manifest.name,
                description=manifest.description,
                checksum=checksum,
                files=PackFilesModel.from_pack_files(files),
                builtin=False,
                published=False,
                created_at=self._clock(),
            )
            await uow.packs.add_version(draft)
            detail = {"revision": draft.revision}
            await audit(uow, self._clock, admin, "upload_pack", manifest.id, detail)
            await uow.commit()
        return UploadReport(
            ok=True, version=draft, counts=counts, extends=list(manifest.extends), checksum=checksum
        )


async def _draft(uow: UnitOfWork, version_id: UUID) -> PackVersion:
    version = await uow.packs.get_version(version_id)
    if version is None:
        raise NotFoundError("pack version", version_id)
    if version.published:
        raise DomainError(ONLY_DRAFTS)
    return version


class PublishDraft:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, version_id: UUID) -> UploadReport:
        """Re-validated against the ancestors published now; a failing draft stays a draft."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            found = await uow.packs.get_version(version_id)
            if found is None:
                raise NotFoundError("pack version", version_id)
            await uow.lock_pack(found.pack_id)
            draft = await _draft(uow, version_id)
            files = draft.files.to_pack_files()
            manifest = parse_manifest(files.manifest)
            errors, counts = await _validate(uow, files)
            if errors:
                return UploadReport(ok=False, errors=errors, version=draft, checksum=draft.checksum)
            await uow.packs.set_published(draft.id, manifest.name, manifest.description)
            detail = {"revision": draft.revision}
            await audit(uow, self._clock, admin, "publish_pack", draft.pack_id, detail)
            await uow.commit()
        live = draft.model_copy(update={"published": True})
        return UploadReport(
            ok=True,
            version=live,
            counts=counts,
            extends=list(manifest.extends),
            checksum=draft.checksum,
        )


class DiscardDraft:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, version_id: UUID) -> None:
        require_admin(admin)
        async with self._uow_factory() as uow:
            draft = await _draft(uow, version_id)
            await uow.packs.delete_draft(draft.id)
            detail = {"revision": draft.revision}
            await audit(uow, self._clock, admin, "discard_pack", draft.pack_id, detail)
            await uow.commit()


class ExportVersion:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, admin: User, version_id: UUID) -> tuple[str, bytes]:
        require_admin(admin)
        async with self._uow_factory() as uow:
            version = await uow.packs.get_version(version_id)
        if version is None:
            raise NotFoundError("pack version", version_id)
        return f"{version.pack_id}-r{version.revision}.zip", write_zip(
            version.files.to_pack_files()
        )


# --- the packs page ----------------------------------------------------------------------


@dataclass(frozen=True)
class PackRow:
    pack_id: str
    name: str
    versions: list[PackVersion]


class ListPackVersions:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, admin: User, pack_id: str | None = None) -> list[PackRow]:
        require_admin(admin)
        async with self._uow_factory() as uow:
            versions = await uow.packs.versions(pack_id)
        rows: dict[str, list[PackVersion]] = {}
        for v in versions:
            rows.setdefault(v.pack_id, []).append(v)
        return [
            PackRow(pack_id, next((v.name for v in vs if v.published), vs[0].name), vs)
            for pack_id, vs in sorted(rows.items())
        ]


# --- browsing a version's entries, and the default pack ---------------------------------


@dataclass(frozen=True)
class EntryRow:
    id: str
    name: str
    dump: str  # the entry as JSON, cut at DUMP_CAP characters


@dataclass(frozen=True)
class EntriesPage:
    version: PackVersion
    kinds: Mapping[str, int]
    kind: str  # "": none chosen
    entries: list[EntryRow]
    errors: list[str]  # why it doesn't resolve today (its own entries are shown instead)


def _dump(entry: ContentEntry) -> str:
    text = json.dumps(entry.model_dump(mode="json"), indent=1, sort_keys=True, ensure_ascii=False)
    return text if len(text) <= DUMP_CAP else text[: DUMP_CAP - 1] + "\u2026"


async def _resolved_entries(
    uow: UnitOfWork, version: PackVersion
) -> tuple[list[ContentEntry], list[str]]:
    """The entries a new game would get from this version (its published ancestors'
    included), or, when it doesn't resolve today, its own entries and the reasons."""
    files = version.files.to_pack_files()
    try:
        manifest = parse_manifest(files.manifest)
        ancestors = await published_chain(uow, manifest.extends)
        resolved = await asyncio.to_thread(load_pack, manifest.id, _with(files, ancestors))
    except PackError as e:
        parsed, _ = await asyncio.to_thread(parse_pack_partial, files)
        return ([e for e, _ in parsed.entries] if parsed is not None else []), e.errors
    return list(resolved.registry.entries()), []


class BrowseEntries:
    """One version's entries by kind, as a new game would get them (drafts too)."""

    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, admin: User, version_id: UUID, kind: str) -> EntriesPage:
        require_admin(admin)
        async with self._uow_factory() as uow:
            version = await uow.packs.get_version(version_id)
            if version is None:
                raise NotFoundError("pack version", version_id)
            entries, errors = await _resolved_entries(uow, version)
        kinds = dict(Counter[str](e.kind for e in entries))
        rows = sorted(
            (EntryRow(e.id, e.name or e.id, _dump(e)) for e in entries if e.kind == kind),
            key=lambda r: r.id,
        )
        return EntriesPage(version, kinds, kind if kind in kinds else "", rows, errors)


class SetDefaultPack:
    """The pack the new-game wizard suggests first; "" clears it."""

    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock, live: LiveSettings) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._live = live

    async def execute(self, admin: User, pack_id: str) -> None:
        require_admin(admin)
        pack_id = pack_id.strip()
        async with self._uow_factory() as uow:
            if pack_id:
                if await uow.packs.latest_published(pack_id) is None:
                    raise DomainError(f"There's no published pack called {pack_id[:40]}.")
                await uow.settings.put(DEFAULT_PACK_KEY, pack_id, self._clock(), admin.id)
            else:  # stored as "": cleared on purpose, so start-up won't pick one again
                await uow.settings.put(DEFAULT_PACK_KEY, "", self._clock(), admin.id)
            await audit(
                uow, self._clock, admin, "set_default_pack", pack_id or "none", {"pack_id": pack_id}
            )
            await uow.commit()
        await self._live.refresh()
