"""Showing a picture: the stored one, else queue it (it's asked for, so it's needed now).

A game picture is only for the game's owner (or an admin). Inside a game, a creature or
item from the pack snapshot is the pack's picture (shared by every game), and a member who
was a GM person keeps that person's picture.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from taleweaver_server.domain.models import Game, GameStatus, User, UserRole
from taleweaver_server.domain.pictures import PictureData, PictureKey
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import EntityKind

from .making import queue_picture
from .subjects import PictureSubjects, game_pack_id


@dataclass(frozen=True)
class Queued:
    """Not made yet: it's queued (or being made); ask again in a little while."""


QUEUED: Final = Queued()
PER_HOUR: Final = 100  # new pictures one player may queue an hour (~30 GPU minutes)


class QueueAllowance:
    """How many new pictures each player may queue within an hour (in memory): a scripted
    player can't keep the GPU busy for hours. Admins' asks aren't counted."""

    WINDOW = timedelta(hours=1)

    def __init__(self, clock: Clock, per_hour: int = PER_HOUR) -> None:
        self._clock, self._per_hour = clock, per_hour
        self._taken: dict[UUID, list[datetime]] = {}

    def take(self, user: User) -> bool:
        """One more queued picture for `user`, if their hour allows it."""
        if user.role == UserRole.ADMIN:
            return True
        now = self._clock()
        recent = [t for t in self._taken.get(user.id, []) if t > now - self.WINDOW]
        if len(recent) >= self._per_hour:
            self._taken[user.id] = recent
            return False
        self._taken[user.id] = [*recent, now]
        return True


def can_see(user: User, game: Game | None) -> bool:
    if game is None or game.status == GameStatus.ARCHIVED:
        return False
    admin = user.role == UserRole.ADMIN and not user.disabled
    return admin or game.owner_id == user.id


async def actual_key(uow: UnitOfWork, game: Game, asked: PictureKey) -> PictureKey | None:
    """The key a game's picture is kept under (None: nothing in this game by that id)."""
    if asked.kind in ("creature", "item"):
        found = await uow.content.entry(game.id, asked.kind, asked.subject)
        if found is None:
            return None
        if found[1]:  # the GM made it: this game's own
            return asked
        return PictureKey.of("pack", game_pack_id(game), asked.kind, asked.subject)
    if asked.kind == "member":
        entity = await uow.entities.get(game.id, asked.subject)
        if entity is not None and entity.kind == EntityKind.PERSON:
            return PictureKey.of("game", str(game.id), "entity", asked.subject)
    return asked


class ShowPicture:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        subjects: PictureSubjects,
        clock: Clock,
        *,
        enabled: bool,
        allowance: QueueAllowance | None = None,
    ) -> None:
        self._uow_factory, self._subjects, self._clock = uow_factory, subjects, clock
        self.enabled = enabled
        self._allowance = allowance or QueueAllowance(clock)

    async def execute(self, user: User, asked: PictureKey) -> PictureData | Queued | None:
        """The picture, QUEUED, or None: off, not allowed, unknown, secret or failed."""
        if not self.enabled:
            return None
        async with self._uow_factory() as uow:
            located = await self._locate(uow, user, asked)
            if located is None:
                return None
            key, hint = located
            stored = await uow.pictures.get(key.text)
            if stored is not None:
                return stored
            queued = await self._queue(uow, user, key, hint)
            await uow.commit()
        return queued

    async def _queue(
        self, uow: UnitOfWork, user: User, key: PictureKey, hint: UUID | None
    ) -> Queued | None:
        """Queue the missing picture, unless it failed, can't be made or is over the
        player's hour; asked again while it's on its way, it costs nothing."""
        if key.text in await uow.jobs.unfinished("picture", key.text):
            return QUEUED
        if any(j.key == key.text for j in await uow.jobs.failed("picture", key.text)):
            return None
        if await self._subjects.resolve(uow, key, game_hint=hint) is None:
            return None
        if not self._allowance.take(user):
            return None  # this player's hour is used up: the sigil will do
        await queue_picture(uow, key, now=self._clock(), game_hint=hint)
        return QUEUED

    async def _locate(
        self, uow: UnitOfWork, user: User, asked: PictureKey
    ) -> tuple[PictureKey, UUID | None] | None:
        """Where the asked picture is kept, and the game it was asked from."""
        if asked.game_id is None:
            return asked, None
        game = await uow.games.get(asked.game_id)
        if game is None or not can_see(user, game):
            return None
        key = await actual_key(uow, game, asked)
        return (key, game.id) if key is not None else None
