"""Publishing pack versions: validated against their published ancestors, never twice."""

from collections.abc import Iterable
from dataclasses import dataclass

from taleweaver_engine.packs import (
    PackFiles,
    ResolvedPack,
    load_pack,
    pack_fingerprint,
    parse_manifest,
)

from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import PackVersion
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


async def latest_chain(uow: UnitOfWork, pack_id: str) -> dict[str, PackVersion]:
    """The pack's latest published version with its ancestors' (the pack last). Raises
    NotFoundError for an unpublished pack."""
    top = await uow.packs.latest_published(pack_id)
    if top is None:
        raise NotFoundError("pack", pack_id)
    return {**await published_chain(uow, parse_manifest(top.files.manifest).extends), pack_id: top}


async def resolve_latest(
    uow: UnitOfWork, pack_id: str, *, validate: bool
) -> tuple[dict[str, PackVersion], ResolvedPack]:
    """The pack's latest published version with its ancestors', merged (PackError if they
    no longer fit together). Raises NotFoundError for an unpublished pack."""
    chain = await latest_chain(uow, pack_id)
    resolved = load_pack(
        pack_id, {i: v.files.to_pack_files() for i, v in chain.items()}, validate=validate
    )
    return chain, resolved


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
            version = PackVersion.new(
                manifest,
                files,
                checksum=checksum,
                revision=await uow.packs.next_revision(manifest.id),
                published=True,
                builtin=builtin,
                now=self._clock(),
            )
            await uow.packs.add_version(version)
            await uow.commit()
        return PublishResult(version, created=True)
