"""Pack uploads for tests: zips of pack files, and a shelf with an admin and the base pack."""

import io
import zipfile
from dataclasses import dataclass
from typing import Any

from builders import FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from pack_builders import pack_files
from taleweaver_engine.packs import PackFiles
from taleweaver_server.application.pack_admin import UploadPack
from taleweaver_server.application.packs import PublishPackVersion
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
