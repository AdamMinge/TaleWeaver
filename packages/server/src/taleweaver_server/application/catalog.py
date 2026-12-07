"""What can be played: published packs and the classes (archetypes) each offers."""

from taleweaver_engine.content import Archetype
from taleweaver_protocol import ArchetypeInfo, PackInfo

from taleweaver_server.domain.ports import UnitOfWorkFactory

from .packs import resolve_latest
from .pictures.paths import pack_picture
from .settings import default_pack_of


class ListPacks:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self) -> list[PackInfo]:
        async with self._uow_factory() as uow:
            summaries = await uow.packs.list_packs()
            default = default_pack_of(await uow.settings.all())
        return [
            PackInfo(
                pack_id=s.pack_id,
                name=s.name,
                description=s.description,
                builtin=s.builtin,
                revision=s.latest_revision,
                default=s.pack_id == default,
            )
            for s in summaries
        ]


class ListArchetypes:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(self, pack_id: str) -> list[ArchetypeInfo]:
        async with self._uow_factory() as uow:
            _, resolved = await resolve_latest(uow, pack_id, validate=False)
        return [
            ArchetypeInfo(
                id=a.id,
                name=a.name,
                attributes=a.attributes.model_dump(),
                skills=dict(a.skills),
                abilities=list(a.abilities),
                picture=pack_picture(pack_id, "archetype", a.id),
            )
            for a in resolved.registry.all_of(Archetype)
        ]
