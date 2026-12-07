"""The `picture` job: resolve the key, ask the generator, keep the picture.

When the generator can't be reached (a laptop asleep, say) the job waits without using an
attempt, and the runner pauses: trying each queued picture against it would only waste
time. An error from the generator itself retries, then gives up like any job.
"""

from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from taleweaver_server.domain.errors import ImagesUnavailableError
from taleweaver_server.domain.memory import Job
from taleweaver_server.domain.pictures import Picture, PictureKey
from taleweaver_server.domain.ports import Clock, ImageGenerator, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import Entity, EntityKind

from ..jobs import Pause, Postpone
from .prompt import build_request
from .subjects import PictureSubjects

UNAVAILABLE_WAIT: Final = timedelta(minutes=10)
BATCH: Final = 10  # a batch's priority: everything else (0) runs first


async def queue_picture(  # noqa: PLR0913 - which picture, when, and how urgently
    uow: UnitOfWork,
    key: PictureKey,
    *,
    now: datetime,
    priority: int = 0,
    remake: bool = False,
    game_hint: UUID | None = None,
) -> None:
    """Queue the picture `key` shows (a remake asks for the next seed); nothing happens
    while one is already queued or being made."""
    remakes = 0
    if remake and (info := await uow.pictures.info(key.text)) is not None:
        remakes = info.remakes + 1
    payload = {
        "key": key.text,
        "remakes": remakes,
        "game_hint": str(game_hint) if game_hint else None,
    }
    await uow.jobs.enqueue("picture", key.game_id, key.text, payload, now, priority=priority)


PICTURED: Final = frozenset({EntityKind.PERSON, EntityKind.PLACE, EntityKind.FACTION})


def newly_shown(before: Entity | None, after: Entity) -> bool:
    """The player can now see a person, place or faction they couldn't before."""
    return after.kind in PICTURED and not after.secret and (before is None or before.secret)


class PictureQueue:
    """Queues the pictures that will soon be wanted: a new hero, a person or place the
    player meets. Given only when pictures are on."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    async def member(self, uow: UnitOfWork, game_id: UUID, member_id: str) -> None:
        key = PictureKey.of("game", str(game_id), "member", member_id)
        await queue_picture(uow, key, now=self._clock())

    async def shown(self, uow: UnitOfWork, before: Entity | None, after: Entity) -> None:
        if newly_shown(before, after):
            key = PictureKey.of("game", str(after.game_id), "entity", after.id)
            await queue_picture(uow, key, now=self._clock())


class MakePicture:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        generator: ImageGenerator,
        subjects: PictureSubjects,
        clock: Clock,
        pause: Pause,
    ) -> None:
        self._uow_factory, self._generator, self._subjects = uow_factory, generator, subjects
        self._clock, self._pause = clock, pause

    async def handle(self, job: Job) -> None:
        key = PictureKey.parse(str(job.payload["key"]))
        remakes = int(job.payload.get("remakes") or 0)
        hint = job.payload.get("game_hint")
        async with self._uow_factory() as uow:
            existing = await uow.pictures.info(key.text)
            if existing is not None and existing.remakes >= remakes:
                return  # made meanwhile (two asked at once): only a remake replaces it
            if hint is not None and await uow.games.get(UUID(str(hint))) is None:
                hint = None  # the game went away: the pack's own words will do
            found = await self._subjects.resolve(
                uow, key, game_hint=UUID(str(hint)) if hint else None
            )
        if found is None:
            return  # gone, secret or not a thing with a picture: nothing to make
        request = build_request(found.art, found.framing, key, found.subject, remakes=remakes)
        try:
            data = await self._generator.generate(request)
        except ImagesUnavailableError:
            until = self._clock() + UNAVAILABLE_WAIT
            self._pause.until = until
            raise Postpone(until) from None
        picture = Picture(
            key=key.text,
            pack_id=found.pack_id,
            game_id=found.game_id,
            kind=key.kind,
            subject_id=key.subject,
            prompt=request.prompt,
            negative=request.negative,
            style_hash=request.style_hash,
            seed=request.seed,
            remakes=remakes,
            checkpoint=self._generator.checkpoint,
            width=request.width,
            height=request.height,
            created_at=self._clock(),
        )
        async with self._uow_factory() as uow:
            await uow.pictures.put(picture, data)
            await uow.commit()
