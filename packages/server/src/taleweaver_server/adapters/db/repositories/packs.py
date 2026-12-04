"""SQL repositories: Packs and their versions."""

from typing import Any
from uuid import UUID

from sqlalchemy import Row, delete, func, insert, not_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import (
    PackFilesModel,
    PackSummary,
    PackVersion,
)

from ..tables import (
    pack_versions,
    packs,
)


def _version(row: Row[Any]) -> PackVersion:
    """A version row joined with its pack's name, description and builtin flag."""
    data = row._asdict()
    files = PackFilesModel.model_validate(data.pop("files"))
    return PackVersion(
        id=data["id"],
        pack_id=data["pack_id"],
        revision=data["revision"],
        manifest_version=data["manifest_version"],
        name=data["name"],
        description=data["description"],
        checksum=data["checksum"],
        files=files,
        builtin=data["builtin"],
        published=data["published"],
        created_at=data["created_at"],
    )


_VERSION_COLUMNS = (
    *pack_versions.c,
    packs.c.name,
    packs.c.description,
    packs.c.builtin,
)


class SqlPacks:
    """Versions keep their pack's name/description/builtin on the pack row (latest wins)."""

    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    def _select(self) -> Any:
        return select(*_VERSION_COLUMNS).join(packs, packs.c.id == pack_versions.c.pack_id)

    async def add_version(self, version: PackVersion) -> None:
        pack_row = {
            "id": version.pack_id,
            "name": version.name,
            "description": version.description,
            "builtin": version.builtin,
            "created_at": version.created_at,
        }
        upsert = pg_insert(packs).values(**pack_row)
        await self.conn.execute(  # a draft never renames the live pack
            upsert.on_conflict_do_update(
                index_elements=[packs.c.id],
                set_={
                    "name": version.name,
                    "description": version.description,
                    "builtin": version.builtin,
                },
            )
            if version.published
            else upsert.on_conflict_do_nothing(index_elements=[packs.c.id])
        )
        await self.conn.execute(
            insert(pack_versions).values(
                id=version.id,
                pack_id=version.pack_id,
                revision=version.revision,
                manifest_version=version.manifest_version,
                checksum=version.checksum,
                files=version.files.model_dump(mode="json"),
                published=version.published,
                created_at=version.created_at,
            )
        )

    async def _one(self, query: Any) -> PackVersion | None:
        row = (await self.conn.execute(query)).first()
        return _version(row) if row else None

    async def get_version(self, id: UUID) -> PackVersion | None:
        return await self._one(self._select().where(pack_versions.c.id == id))

    async def latest_published(self, pack_id: str) -> PackVersion | None:
        return await self._one(
            self._select()
            .where(pack_versions.c.pack_id == pack_id, pack_versions.c.published)
            .order_by(pack_versions.c.revision.desc())
            .limit(1)
        )

    async def versions(self, pack_id: str | None) -> list[PackVersion]:
        query = self._select()
        if pack_id is not None:
            query = query.where(pack_versions.c.pack_id == pack_id)
        query = query.order_by(pack_versions.c.pack_id, pack_versions.c.revision.desc())
        return [_version(r) for r in await self.conn.execute(query)]

    async def set_published(self, id: UUID, name: str, description: str) -> None:
        result = await self.conn.execute(
            update(pack_versions)
            .where(pack_versions.c.id == id)
            .values(published=True)
            .returning(pack_versions.c.pack_id)
        )
        pack_id = result.scalar_one_or_none()
        if pack_id is None:
            raise NotFoundError("pack version", id)
        await self.conn.execute(
            update(packs).where(packs.c.id == pack_id).values(name=name, description=description)
        )

    async def delete_draft(self, id: UUID) -> bool:
        result = await self.conn.execute(
            delete(pack_versions).where(pack_versions.c.id == id, not_(pack_versions.c.published))
        )
        return bool(result.rowcount)

    async def next_revision(self, pack_id: str) -> int:
        query = select(func.coalesce(func.max(pack_versions.c.revision), 0)).where(
            pack_versions.c.pack_id == pack_id
        )
        return int((await self.conn.execute(query)).scalar_one()) + 1

    async def list_packs(self) -> list[PackSummary]:
        latest = (
            select(pack_versions.c.pack_id, func.max(pack_versions.c.revision).label("latest"))
            .where(pack_versions.c.published)
            .group_by(pack_versions.c.pack_id)
            .subquery()
        )
        query = (
            select(packs, latest.c.latest)
            .join(latest, latest.c.pack_id == packs.c.id)
            .order_by(packs.c.id)
        )
        return [
            PackSummary(
                pack_id=r.id,
                name=r.name,
                description=r.description,
                builtin=r.builtin,
                latest_revision=r.latest,
            )
            for r in await self.conn.execute(query)
        ]
