"""Publishing pack versions: validated against their published ancestors, never twice."""

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import uuid4

from taleweaver_engine.packs import PackFiles, load_pack, pack_fingerprint, parse_manifest

from taleweaver_server.domain.models import PackFilesModel, PackVersion
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory


@dataclass(frozen=True)
class PublishResult:
    version: PackVersion
    created: bool  # False: these exact files are already the latest published version


async def published_chain(uow: UnitOfWork, extends: Iterable[str]) -> dict[str, PackVersion]:
    """The latest published version of every ancestor, following `extends` transitively.
    A missing ancestor is left out (resolving then reports it)."""
    found: dict[str, PackVersion] = {}
    pending = list(extends)
    while pending:
        pack_id = pending.pop(0)
        if pack_id in found:
            continue
        version = await uow.packs.latest_published(pack_id)
        if version is None:
            continue
        found[pack_id] = version
        pending += parse_manifest(version.files.manifest).extends
    return found


class PublishPackVersion:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def execute(self, files: PackFiles, *, builtin: bool = False) -> PublishResult:
        manifest = parse_manifest(files.manifest)
        checksum = pack_fingerprint(files)
        async with self._uow_factory() as uow:
            await uow.lock_pack(manifest.id)  # one publish per pack at a time
            latest = await uow.packs.latest_published(manifest.id)
            if latest is not None and latest.checksum == checksum:
                return PublishResult(latest, created=False)
            ancestors = await published_chain(uow, manifest.extends)
            load_pack(  # validates; raises PackError listing every problem
                manifest.id,
                {manifest.id: files, **{i: v.files.to_pack_files() for i, v in ancestors.items()}},
            )
            version = PackVersion(
                id=uuid4(),
                pack_id=manifest.id,
                revision=await uow.packs.next_revision(manifest.id),
                manifest_version=manifest.version,
                name=manifest.name,
                description=manifest.description,
                checksum=checksum,
                files=PackFilesModel.from_pack_files(files),
                builtin=builtin,
                published=True,
                created_at=self._clock(),
            )
            await uow.packs.add_version(version)
            await uow.commit()
        return PublishResult(version, created=True)
