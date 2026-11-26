"""Packs and their classes, for the new-game wizard."""

from fastapi import APIRouter
from taleweaver_protocol import ArchetypeInfo, PackInfo

from .deps import ServicesDep, UserDep

router = APIRouter()


@router.get("/packs")
async def packs(_: UserDep, services: ServicesDep) -> list[PackInfo]:
    return await services.list_packs.execute()


@router.get("/packs/{pack_id}/archetypes")
async def archetypes(pack_id: str, _: UserDep, services: ServicesDep) -> list[ArchetypeInfo]:
    return await services.list_archetypes.execute(pack_id)
