"""A published pack with an art style, a player and a game in it, for picture tests."""

from datetime import timedelta
from uuid import UUID

from builders import T0, FakeClock, user
from fakes import FakeImageGenerator, MemoryStore, memory_uow_factory
from pack_builders import FIGHT_ENTRIES, pack_files
from taleweaver_engine.packs import PackFiles
from taleweaver_server.application.games import CreateGame, NewGame
from taleweaver_server.application.jobs import Pause, RunNextJob
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.pictures.making import MakePicture
from taleweaver_server.application.pictures.subjects import PictureSubjects
from taleweaver_server.domain.models import User
from taleweaver_server.domain.ports import UnitOfWorkFactory

ART = """art:
  style: grim oil
  avoid: text, blur
  framing:
    item: "{subject} on cloth"
"""
WOLF = "  description: A lean grey wolf.\n"


def styled_pack(art: str = ART, entries: str = FIGHT_ENTRIES) -> PackFiles:
    files = pack_files(entries=entries)
    return PackFiles(manifest=files.manifest + art, entries=files.entries, setting=files.setting)


def with_wolf_description(text: str) -> str:
    return FIGHT_ENTRIES.replace("  id: wolf\n", f"  id: wolf\n  description: {text}\n")


async def picture_world(
    factory: UnitOfWorkFactory, *, pack: PackFiles | None = None
) -> tuple[User, UUID]:
    """The base pack (with art), the player Mira and her game: the hero Mira, a soldier."""
    owner = user()
    await PublishPackVersion(factory, lambda: T0).execute(pack or styled_pack())
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    game_id = await CreateGame(factory, lambda: T0, lambda: 7).execute(
        NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Ashes",
        )
    )
    return owner, game_id


class Rig:
    """A picture worker over a memory store: the runner, its pause and a fake generator."""

    def __init__(self, store: MemoryStore | None = None) -> None:
        self.store = store or MemoryStore()
        self.factory = memory_uow_factory(self.store)
        self.clock = FakeClock()
        self.images = FakeImageGenerator()
        self.pause = Pause()
        self.subjects = PictureSubjects()
        maker = MakePicture(self.factory, self.images, self.subjects, self.clock, self.pause)
        self.runner = RunNextJob(
            self.factory, {"picture": maker.handle}, self.clock, kinds={"picture"}, pause=self.pause
        )

    async def run_all(self) -> int:
        ran = 0
        while await self.runner.execute():
            ran += 1
        return ran

    def later(self, minutes: int) -> None:
        self.clock.advance(minutes=minutes)


TEN_MINUTES = timedelta(minutes=10)
