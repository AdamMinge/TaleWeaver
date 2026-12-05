"""Pack uploads: an untrusted zip read in memory, a draft until published, and exports."""

import io
import re
import zipfile
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest
from builders import FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from pack_builders import BASE_ENTRIES, pack_files
from taleweaver_engine.packs import PackFiles
from taleweaver_server.application.catalog import ListPacks
from taleweaver_server.application.pack_admin import (
    BrowseEntries,
    DiscardDraft,
    ExportVersion,
    PackUploadError,
    PublishDraft,
    SetDefaultPack,
    UploadPack,
    read_zip,
)
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.settings import LiveSettings
from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import User, UserRole


def zip_of(files: dict[str, bytes | str], *, symlink: str = "") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = 0o120777 << 16
            z.writestr(info, "pack.yml")
    return buffer.getvalue()


def as_zip(files: PackFiles, folder: str = "") -> bytes:
    contents: dict[str, bytes | str] = {f"{folder}pack.yml": files.manifest}
    contents |= {f"{folder}{name}": text for name, text in files.entries.items()}
    if files.setting:
        contents[f"{folder}setting.md"] = files.setting
    return zip_of(contents)


@dataclass
class Shelf:
    store: MemoryStore
    clock: FakeClock
    admin: User

    @property
    def factory(self) -> Any:
        return memory_uow_factory(self.store)

    def upload(self) -> UploadPack:
        return UploadPack(self.factory, self.clock)

    async def audit(self) -> list[str]:
        async with self.factory() as uow:
            return [e.action for e in await uow.audit.recent(50, 0)]


async def shelf(published: bool = True) -> Shelf:
    store, clock = MemoryStore(), FakeClock()
    admin = user("root", role=UserRole.ADMIN)
    async with memory_uow_factory(store)() as uow:
        await uow.users.add(admin)
        await uow.commit()
    if published:
        await PublishPackVersion(memory_uow_factory(store), clock).execute(pack_files())
    return Shelf(store, clock, admin)


def test_read_zip_accepts_root_and_one_folder() -> None:
    files = pack_files(version=2)
    for folder in ("", "base/"):
        got = read_zip(as_zip(files, folder))
        assert got.manifest == files.manifest and dict(got.entries) == dict(files.entries)
        assert got.setting == files.setting


@pytest.mark.parametrize(
    ("data", "sentence"),
    [
        (b"not a zip at all", "isn't a zip"),
        (zip_of({"a/b/pack.yml": "x"}), "one folder"),
        (zip_of({"pack.yml": "x", "../evil.yaml": "x"}), "isn't allowed"),
        (zip_of({"pack.yml": "x", "/abs.yaml": "x"}), "isn't allowed"),
        (zip_of({"pack.yml": "x", "a\\\\b.yaml": "x"}), "isn't allowed"),
        (zip_of({"pack.yml": "x", "notes.txt": "x"}), "isn't a pack file"),
        (zip_of({"core.yaml": "[]"}), "no pack.yml"),
        (zip_of({"pack.yml": b"\xff\xfe bad"}), "isn't UTF-8"),
        (zip_of({"pack.yml": "x"}, symlink="link.yaml"), "isn't allowed"),
        (zip_of({f"f{i}.yaml": "[]" for i in range(401)} | {"pack.yml": "x"}), "too many files"),
        (zip_of({"pack.yml": "x", "big.yaml": "a" * (21 * 1024 * 1024)}), "too large"),
        (b"x" * (5 * 1024 * 1024 + 1), "too large"),
    ],
)
def test_read_zip_refusals(data: bytes, sentence: str) -> None:
    with pytest.raises(PackUploadError, match=re.escape(sentence)):
        read_zip(data)


async def test_an_invalid_upload_reports_every_problem_and_stores_nothing() -> None:
    s = await shelf()
    broken = pack_files(
        entries=BASE_ENTRIES
        + "\n- {kind: item, id: axe, slot: nowhere, value: 1}\n- {kind: skill, id: oops}\n",
        version=2,
    )
    report = await s.upload().execute(s.admin, as_zip(broken))
    assert not report.ok and report.version is None and len(report.errors) >= 2
    async with s.factory() as uow:
        assert [v.revision for v in await uow.packs.versions("base")] == [1]
    assert await s.audit() == []


async def test_a_valid_upload_is_a_draft_until_published() -> None:
    s = await shelf()
    newer = pack_files(
        entries=BASE_ENTRIES
        + "\n- {kind: item, id: axe, slot: main_hand, value: 12, attack: {source: slash, power: 6}}\n",
        version=2,
    )
    report = await s.upload().execute(s.admin, as_zip(newer))
    assert report.ok and report.version is not None and not report.version.published
    assert report.counts["item"] == 3 and report.extends == [] and report.checksum
    assert [p.revision for p in await ListPacks(s.factory).execute()] == [1]  # players see r1
    s.clock.advance(seconds=1)  # the log is newest first
    published = await PublishDraft(s.factory, s.clock).execute(s.admin, report.version.id)
    assert published.ok
    assert [p.revision for p in await ListPacks(s.factory).execute()] == [2]
    assert await s.audit() == ["publish_pack", "upload_pack"]


async def test_the_same_files_as_the_latest_are_refused() -> None:
    s = await shelf()
    with pytest.raises(
        DomainError, match=re.escape("These files are already the latest published version.")
    ):
        await s.upload().execute(s.admin, as_zip(pack_files()))


async def test_publish_re_validates_against_todays_ancestors() -> None:
    s = await shelf()
    child = pack_files(
        "child",
        extends="base",
        entries="- {kind: archetype, id: duelist, attributes: {agility: 4}, equipment: {main_hand: sword}}\n",
    )
    draft = await s.upload().execute(s.admin, as_zip(child))
    assert draft.ok and draft.version is not None
    no_sword = BASE_ENTRIES.replace(
        "- {kind: item, id: sword, slot: main_hand, value: 10, attack: {source: slash, power: 4}}\n",
        "",
    ).replace("  equipment: {main_hand: sword}\n", "")
    await PublishPackVersion(s.factory, s.clock).execute(pack_files(entries=no_sword, version=2))
    again = await PublishDraft(s.factory, s.clock).execute(s.admin, draft.version.id)
    assert not again.ok and any("sword" in e for e in again.errors)
    async with s.factory() as uow:
        stored = await uow.packs.get_version(draft.version.id)
    assert stored is not None and not stored.published


async def test_discard_only_drafts() -> None:
    s = await shelf()
    newer = pack_files(version=3, setting="# Another world")
    draft = await s.upload().execute(s.admin, as_zip(newer))
    assert draft.version is not None
    s.clock.advance(seconds=1)
    await DiscardDraft(s.factory, s.clock).execute(s.admin, draft.version.id)
    async with s.factory() as uow:
        live = await uow.packs.latest_published("base")
    assert live is not None
    with pytest.raises(DomainError, match="Only a draft"):
        await DiscardDraft(s.factory, s.clock).execute(s.admin, live.id)
    assert await s.audit() == ["discard_pack", "upload_pack"]


async def test_export_round_trips_through_read_zip() -> None:
    s = await shelf()
    async with s.factory() as uow:
        live = await uow.packs.latest_published("base")
    assert live is not None
    name, data = await ExportVersion(s.factory).execute(s.admin, live.id)
    assert name == "base-r1.zip"
    again = read_zip(data)
    original = pack_files()
    assert again.manifest == original.manifest and dict(again.entries) == dict(original.entries)
    assert again.setting == original.setting


async def test_browse_entries_by_kind() -> None:
    s = await shelf()
    async with s.factory() as uow:
        live = await uow.packs.latest_published("base")
    assert live is not None
    page = await BrowseEntries(s.factory).execute(s.admin, live.id, "")
    assert page.kinds == {"status": 2, "source": 2, "skill": 1, "item": 2, "archetype": 2}
    assert page.kind == "" and page.entries == []  # no kind asked: none listed
    items = await BrowseEntries(s.factory).execute(s.admin, live.id, "item")
    assert [e.id for e in items.entries] == ["potion", "sword"]
    sword = items.entries[1]
    assert sword.name and '"slot": "main_hand"' in sword.dump
    long = "x" * 5000
    huge = pack_files(
        entries=BASE_ENTRIES
        + f"\n- {{kind: ability, id: tome, description: {long}, target: self,"
        + " effects: [{heal: {power: 1}}]}\n",
        version=2,
    )
    draft = await s.upload().execute(s.admin, as_zip(huge))
    assert draft.version is not None, draft.errors
    tome = await BrowseEntries(s.factory).execute(s.admin, draft.version.id, "ability")
    (dump,) = (e.dump for e in tome.entries if e.id == "tome")
    assert len(dump) == 2000 and dump.endswith("\u2026")
    with pytest.raises(NotFoundError):
        await BrowseEntries(s.factory).execute(s.admin, uuid4(), "item")


async def test_default_pack_must_be_published_and_is_marked_in_the_catalog() -> None:
    s = await shelf()
    live = live_settings(s)
    set_default = SetDefaultPack(s.factory, s.clock, live)
    with pytest.raises(DomainError, match=re.escape("There's no published pack called nowhere.")):
        await set_default.execute(s.admin, "nowhere")
    draft_only = await s.upload().execute(s.admin, as_zip(pack_files("sea", version=1)))
    assert draft_only.ok
    with pytest.raises(DomainError, match="no published pack called sea"):
        await set_default.execute(s.admin, "sea")
    assert [p.default for p in await ListPacks(s.factory).execute()] == [False]
    s.clock.advance(seconds=1)  # the log is newest first
    await set_default.execute(s.admin, "base")
    assert live.snapshot.default_pack == "base"  # refreshed on save
    assert [(p.pack_id, p.default) for p in await ListPacks(s.factory).execute()] == [
        ("base", True)
    ]
    assert await s.audit() == ["set_default_pack", "upload_pack"]
    await set_default.execute(s.admin, "")  # no default
    assert [p.default for p in await ListPacks(s.factory).execute()] == [False]


def live_settings(s: Shelf) -> LiveSettings:
    from settings_helpers import DEFAULTS

    return LiveSettings(s.factory, DEFAULTS)


async def test_browsing_shows_what_a_new_game_would_get() -> None:
    s = await shelf()
    child = pack_files(
        "child",
        extends="base",
        entries="- {kind: archetype, id: duelist, attributes: {agility: 4}, equipment: {main_hand: sword}}\n",
    )
    draft = await s.upload().execute(s.admin, as_zip(child))
    assert draft.version is not None
    page = await BrowseEntries(s.factory).execute(s.admin, draft.version.id, "archetype")
    assert page.kinds["item"] == 2 and page.errors == []  # the base pack's items too
    assert [e.id for e in page.entries] == ["duelist", "scout", "soldier"]


# --- review fixes: odd archives, self-extending and built-in packs, the event loop --------


def _patch_sizes(data: bytes, size: int) -> bytes:
    """The zip with every member's declared uncompressed size set to `size` (a lying
    header)."""
    import struct

    out = bytearray(data)
    i = 0
    while (i := out.find(b"PK\x03\x04", i)) != -1:
        struct.pack_into("<I", out, i + 22, size)
        i += 4
    i = 0
    while (i := out.find(b"PK\x01\x02", i)) != -1:
        struct.pack_into("<I", out, i + 24, size)
        i += 4
    return bytes(out)


def _deflated(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buffer.getvalue()


def test_a_lying_size_header_is_refused_without_inflating_the_member() -> None:
    import tracemalloc

    bomb = _patch_sizes(_deflated({"pack.yml": b"a" * (60 * 1024 * 1024)}), 10)
    assert len(bomb) < 5 * 1024 * 1024
    tracemalloc.start()
    try:
        with pytest.raises(PackUploadError):
            read_zip(bomb)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 8 * 1024 * 1024


def test_corrupt_and_encrypted_members_are_refused_with_a_sentence() -> None:
    good = _deflated({"pack.yml": b"id: base\n" * 2000})
    start = good.index(b"pack.yml") + len(b"pack.yml")
    corrupt = good[:start] + bytes(b ^ 0x5A for b in good[start : start + 40]) + good[start + 40 :]
    encrypted = bytearray(good)
    for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = encrypted.find(signature)
        encrypted[i + offset] |= 0x01  # the "encrypted" flag
    for data in (corrupt, bytes(encrypted)):
        with pytest.raises(PackUploadError, match=re.escape("'pack.yml' can't be read")):
            read_zip(data)


def test_a_nul_character_is_refused() -> None:
    files = pack_files()
    with pytest.raises(PackUploadError, match="NUL"):
        read_zip(zip_of({"pack.yml": files.manifest, "setting.md": "dark\x00world"}))


def test_macos_zip_extras_are_ignored() -> None:
    files = pack_files(version=2)
    contents: dict[str, bytes | str] = {"base/pack.yml": files.manifest}
    contents |= {f"base/{name}": text for name, text in files.entries.items()}
    contents |= {
        "base/.DS_Store": b"\x00\x01junk",
        "__MACOSX/base/._pack.yml": b"\x00\x05junk",
        "__MACOSX/base/._core.yaml": b"\x00\x05junk",
    }
    got = read_zip(zip_of(contents))
    assert got.manifest == files.manifest and dict(got.entries) == dict(files.entries)


async def test_a_pack_that_extends_itself_is_validated_as_uploaded() -> None:
    s = await shelf()
    broken = pack_files(
        extends="base",
        entries=BASE_ENTRIES + "\n- {kind: item, id: axe, slot: nowhere, value: 1}\n",
        version=2,
    )
    report = await s.upload().execute(s.admin, as_zip(broken))
    assert not report.ok and report.version is None
    assert any("nowhere" in e or "slot" in e for e in report.errors), report.errors


async def test_a_built_in_pack_id_is_refused() -> None:
    s = await shelf(published=False)
    await PublishPackVersion(s.factory, s.clock).execute(pack_files(), builtin=True)
    with pytest.raises(
        DomainError,
        match=re.escape("base is a built-in pack: upload yours under a new id that extends it."),
    ):
        await s.upload().execute(s.admin, as_zip(pack_files(version=2)))


async def test_validation_runs_off_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    from taleweaver_server.application import pack_admin

    threads: list[str] = []
    real = pack_admin.load_pack

    def watched(*args: Any, **kwargs: Any) -> Any:
        threads.append(threading.current_thread().name)
        return real(*args, **kwargs)

    monkeypatch.setattr(pack_admin, "load_pack", watched)
    s = await shelf()
    report = await s.upload().execute(s.admin, as_zip(pack_files(version=2)))
    assert report.version is not None
    await BrowseEntries(s.factory).execute(s.admin, report.version.id, "item")
    assert len(threads) == 2 and threading.main_thread().name not in threads
