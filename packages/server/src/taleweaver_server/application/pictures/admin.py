"""Pictures in the admin panel: a pack's pictures counted against its latest published
content, batches to make, remake, retry or stop them, one-off remakes, a game's pictures,
and the image service's state. Every change is audited."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final, Literal
from uuid import UUID

from taleweaver_engine.packs import ResolvedPack
from taleweaver_engine.packs.art import FramingKind

from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import User
from taleweaver_server.domain.pictures import Picture, PictureData, PictureKey
from taleweaver_server.domain.ports import Clock, ImageGenerator, UnitOfWork, UnitOfWorkFactory

from ..admin import audit, require_admin
from ..paging import Paging, page_of
from .making import BATCH, queue_picture
from .prompt import style_hash
from .subjects import ENTRY_TYPES, PictureSubjects

State = Literal["made", "older", "missing", "failed"]
STATES: Final[tuple[State, ...]] = ("made", "older", "missing", "failed")
_FRAMING: Final[Mapping[str, FramingKind]] = {  # a pack kind is framed as itself
    "creature": "creature",
    "item": "item",
    "archetype": "archetype",
}

GALLERY_PAGE: Final = 48


@dataclass(frozen=True)
class PictureRow:
    key: str
    kind: str
    subject: str
    name: str
    state: State
    queued: bool  # a job for it is queued or running
    prompt: str = ""  # the prompt it was made from ("" when it isn't made)
    remakes: int = 0


@dataclass(frozen=True)
class KindCounts:
    total: int
    made: int  # older ones included
    older: int
    missing: int
    failed: int
    queued: int


@dataclass(frozen=True)
class PackPicturesView:
    pack_id: str
    counts: dict[str, KindCounts]  # by kind, in ENTRY_TYPES order: the whole pack's
    items: list[PictureRow]  # this page of the ones the filters keep
    paging: Paging


@dataclass(frozen=True)
class ImagesState:
    configured: bool
    reachable: bool
    queued: int  # picture jobs queued or running


def _state(picture: Picture | None, current_hash: str, failed: bool) -> State:
    if picture is not None:
        return "made" if picture.style_hash == current_hash else "older"
    return "failed" if failed else "missing"


def _counts(rows: Iterable[PictureRow]) -> KindCounts:
    rows = list(rows)
    by: dict[str, int] = {s: sum(r.state == s for r in rows) for s in STATES}
    return KindCounts(
        total=len(rows),
        made=by["made"] + by["older"],
        older=by["older"],
        missing=by["missing"],
        failed=by["failed"],
        queued=sum(r.queued for r in rows),
    )


class PictureAdmin:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        subjects: PictureSubjects,
        clock: Clock,
        generator: ImageGenerator | None,
    ) -> None:
        self._uow_factory, self._subjects, self._clock = uow_factory, subjects, clock
        self._generator = generator

    # --- a pack's pictures ----------------------------------------------------------------

    async def _latest(self, uow: UnitOfWork, pack_id: str) -> ResolvedPack:
        latest = await self._subjects.packs.latest(uow, pack_id)
        if latest is None:
            raise NotFoundError("pack", pack_id)
        return latest

    async def _rows(self, uow: UnitOfWork, pack_id: str) -> list[PictureRow]:
        """One row per creature, item and archetype of the latest published pack."""
        latest = await self._latest(uow, pack_id)
        prefix = f"pack/{pack_id}/"
        stored = {p.key: p for p in await uow.pictures.for_pack(pack_id, None)}
        failed = {j.key for j in await uow.jobs.failed("picture", prefix)}
        queued = set(await uow.jobs.unfinished("picture", prefix))
        rows = []
        for kind, entry_type in ENTRY_TYPES.items():
            current = style_hash(latest.art, _FRAMING[kind])
            for entry in latest.registry.all_of(entry_type):
                try:
                    key = PictureKey.of("pack", pack_id, kind, entry.id).text
                except ValueError:
                    continue  # an id no picture key can carry
                picture = stored.get(key)
                rows.append(
                    PictureRow(
                        key=key,
                        kind=kind,
                        subject=entry.id,
                        name=entry.name or entry.id,
                        state=_state(picture, current, key in failed),
                        queued=key in queued,
                        prompt=picture.prompt if picture else "",
                        remakes=picture.remakes if picture else 0,
                    )
                )
        return rows

    async def pack(  # noqa: PLR0913 - the filters and the page
        self,
        admin: User,
        pack_id: str,
        *,
        kind: str = "",
        state: str = "",
        text: str = "",
        page: int = 1,
        size: int = GALLERY_PAGE,
    ) -> PackPicturesView:
        """The counts by kind, and a page of the rows of `kind` in `state` whose name or id
        holds `text` (any case; blank filters keep everything)."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            rows = await self._rows(uow, pack_id)
        counts = {k: _counts(r for r in rows if r.kind == k) for k in ENTRY_TYPES}
        wanted = text.strip().casefold()
        kept = [
            r
            for r in rows
            if kind in ("", r.kind)
            and state in ("", r.state)
            and (wanted in r.name.casefold() or wanted in r.subject.casefold())
        ]
        paging = page_of(page, len(kept), size)
        items = kept[paging.offset : paging.offset + paging.size]
        return PackPicturesView(pack_id=pack_id, counts=counts, items=items, paging=paging)

    async def states(self, admin: User, pack_id: str) -> dict[str, PictureRow]:
        """Each pack picture's row by key ({} while the pack has nothing published)."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            try:
                rows = await self._rows(uow, pack_id)
            except NotFoundError:
                return {}
        return {r.key: r for r in rows}

    async def _batch(
        self, admin: User, pack_id: str, action: str, wanted: set[State], *, remake: bool
    ) -> int:
        require_admin(admin)
        async with self._uow_factory() as uow:
            rows = [r for r in await self._rows(uow, pack_id) if r.state in wanted and not r.queued]
            now = self._clock()
            for row in rows:
                key = PictureKey.parse(row.key)
                await queue_picture(uow, key, now=now, priority=BATCH, remake=remake)
            await audit(uow, self._clock, admin, action, pack_id, {"queued": len(rows)})
            await uow.commit()
        return len(rows)

    async def make_missing(self, admin: User, pack_id: str) -> int:
        """Queue a batch job for every picture the pack lacks (failed ones aside)."""
        return await self._batch(admin, pack_id, "make_pictures", {"missing"}, remake=False)

    async def remake_older(self, admin: User, pack_id: str) -> int:
        """Remake, as a batch, every picture made in an older style."""
        return await self._batch(admin, pack_id, "remake_older_pictures", {"older"}, remake=True)

    async def retry_failed(self, admin: User, pack_id: str) -> int:
        """Try every picture that gave up again, as a batch."""
        return await self._batch(admin, pack_id, "retry_failed_pictures", {"failed"}, remake=False)

    async def stop(self, admin: User, pack_id: str) -> int:
        """Remove the pack's queued batch jobs; running ones finish. How many went."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            gone = await uow.jobs.cancel_queued("picture", f"pack/{pack_id}/", BATCH)
            await audit(uow, self._clock, admin, "stop_pictures", pack_id, {"removed": gone})
            await uow.commit()
        return gone

    # --- one picture ----------------------------------------------------------------------

    async def remake(self, admin: User, key_text: str) -> None:
        """Queue one picture now: the next seed when it's made, else its first."""
        require_admin(admin)
        try:
            key = PictureKey.parse(key_text)
        except ValueError:
            raise NotFoundError("picture", key_text) from None
        async with self._uow_factory() as uow:
            if await self._subjects.resolve(uow, key) is None:
                raise NotFoundError("picture", key_text)
            await queue_picture(uow, key, now=self._clock(), remake=True)
            await audit(uow, self._clock, admin, "remake_picture", key.text)
            await uow.commit()

    async def picture(self, admin: User, key_text: str) -> PictureData | None:
        require_admin(admin)
        async with self._uow_factory() as uow:
            return await uow.pictures.get(key_text)

    # --- a game's pictures and the service --------------------------------------------------

    async def game(self, admin: User, game_id: UUID) -> list[PictureRow]:
        """The game's own pictures (its people, places, members and the GM's creations),
        and the ones that gave up, so they can be made again."""
        require_admin(admin)
        prefix = f"game/{game_id}/"
        async with self._uow_factory() as uow:
            pictures = {p.key: p for p in await uow.pictures.for_game(game_id)}
            failed = [j.key for j in await uow.jobs.failed("picture", prefix)]
            queued = set(await uow.jobs.unfinished("picture", prefix))
            keys = [PictureKey.parse(k) for k in sorted({*pictures, *failed})]
            names = {f"member/{s.id}": s.name for s in await uow.party.members(game_id)}
            names |= {f"entity/{e.id}": e.name for e in await uow.entities.list(game_id)}
            for key in keys:
                if key.kind in ("creature", "item") and (
                    found := await uow.content.entry(game_id, key.kind, key.subject)
                ):
                    names[f"{key.kind}/{key.subject}"] = found[0].name
        rows = []
        for key in keys:
            picture = pictures.get(key.text)
            rows.append(
                PictureRow(
                    key=key.text,
                    kind=key.kind,
                    subject=key.subject,
                    name=names.get(f"{key.kind}/{key.subject}") or key.subject,
                    state="made" if picture else "failed",
                    queued=key.text in queued,
                    prompt=picture.prompt if picture else "",
                    remakes=picture.remakes if picture else 0,
                )
            )
        return rows

    async def status(self, admin: User) -> ImagesState:
        require_admin(admin)
        async with self._uow_factory() as uow:
            queued = len(await uow.jobs.unfinished("picture", ""))
        if self._generator is None:
            return ImagesState(configured=False, reachable=False, queued=queued)
        return ImagesState(configured=True, reachable=await self._generator.ping(), queued=queued)
