"""The games inspector: find games, see everything about one (secrets included, marked),
archive, delete, and export a game as one JSON bundle. Each change and export is audited."""

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from taleweaver_protocol import Panel

from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.memory import Fact, MemoryDoc
from taleweaver_server.domain.models import (
    Game,
    GameSort,
    GameState,
    GameStatus,
    StoredBlock,
    UsageRecord,
    User,
)
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import Entity

from .admin import GameRow, audit, game_rows, require_admin
from .games import GameWorld
from .model_choices import ModelChoices
from .paging import Paging, page_of
from .settings import LiveSettings
from .views import sheet_panel

GAMES_PAGE = 50
STORY_PAGE = 100
TURNS_PAGE = 20
RECENT_USAGE = 50
EVERYTHING = 1_000_000  # an export takes every row
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
WRONG_TITLE = "Type the game's title to delete it."
EXPORT_FORMAT = 1


async def _game(uow: UnitOfWork, game_id: UUID) -> Game:
    game = await uow.games.get(game_id)
    if game is None:
        raise NotFoundError("game", game_id)
    return game


async def _world(uow: UnitOfWork, game: Game) -> GameWorld:
    """The whole game, archived or not (the owner's own views refuse archived ones)."""
    return GameWorld(
        game=game,
        state=await uow.games.get_state(game.id),
        registry=await uow.content.registry(game.id),
        party=tuple(await uow.party.members(game.id)),
        inventory=await uow.inventory.counts(game.id),
        entities=tuple(await uow.entities.list(game.id)),
    )


# --- finding games ---------------------------------------------------------------------


@dataclass(frozen=True)
class GamesPage:
    rows: list[GameRow]
    paging: Paging


class SearchGames:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(  # noqa: PLR0913 - the filters, the page and the order
        self,
        admin: User,
        status: str,
        owner: str,
        text: str,
        page: int,
        *,
        sort: GameSort = "recent",
    ) -> GamesPage:
        require_admin(admin)
        wanted = next((s for s in GameStatus if s.value == status), None)
        async with self._uow_factory() as uow:
            owner_id = None
            if owner.strip():
                found = await uow.users.by_username(owner.strip())
                if found is None:
                    return GamesPage([], page_of(1, 0, GAMES_PAGE))
                owner_id = found.id
            paging = page_of(page, await uow.games.count(wanted, owner_id, text), GAMES_PAGE)
            games = await uow.games.search(
                wanted, owner_id, text, paging.size, paging.offset, sort=sort
            )
            return GamesPage(await game_rows(uow, games), paging)


# --- one game ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GameInspection:
    game: Game
    owner: str
    state: GameState
    party: list[Panel]
    inventory: Mapping[str, int]
    entities: list[Entity]
    facts: list[Fact]
    docs: list[MemoryDoc]
    turns: list[TurnRecord]
    turns_more: bool
    story: list[StoredBlock]
    story_more: bool
    usage_total: Decimal
    usage: list[UsageRecord]


class InspectGame:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def execute(
        self, admin: User, game_id: UUID, story_page: int, turn_page: int
    ) -> GameInspection:
        require_admin(admin)
        async with self._uow_factory() as uow:
            game = await _game(uow, game_id)
            world = await _world(uow, game)
            owner = await uow.users.get(game.owner_id)
            turns = await uow.turns.page(
                game_id, TURNS_PAGE + 1, (max(1, turn_page) - 1) * TURNS_PAGE
            )
            story = await uow.story.page(
                game_id, STORY_PAGE + 1, (max(1, story_page) - 1) * STORY_PAGE
            )
            usage = await uow.usage.records(game_id, EPOCH)
            return GameInspection(
                game=game,
                owner=owner.username if owner else "?",
                state=world.state,
                party=[sheet_panel(world, s) for s in world.party],
                inventory=world.inventory,
                entities=list(world.entities),
                facts=await uow.memory.facts(game_id),
                docs=await uow.memory.all_docs(game_id),
                turns=turns[:TURNS_PAGE],
                turns_more=len(turns) > TURNS_PAGE,
                story=story[:STORY_PAGE],
                story_more=len(story) > STORY_PAGE,
                usage_total=await uow.usage.for_game(game_id),
                usage=usage[-RECENT_USAGE:],
            )


class ArchiveGameAsAdmin:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, game_id: UUID) -> None:
        require_admin(admin)
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await _game(uow, game_id)
            await uow.games.set_status(game_id, GameStatus.ARCHIVED)
            await audit(uow, self._clock, admin, "archive_game", game.title, {"id": str(game_id)})
            await uow.commit()


def same_title(typed: str, title: str) -> bool:
    """What an admin can type for a title: whitespace collapsed (a page shows a double space
    or a tab as one space), Unicode normalised; case still matters."""

    def plain(text: str) -> str:
        return " ".join(unicodedata.normalize("NFC", text).split())

    return plain(typed) == plain(title)


class DeleteGame:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, game_id: UUID, typed_title: str) -> str:
        """Deletes the game and everything it owns; its usage stays. Returns the title."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await _game(uow, game_id)
            if not same_title(typed_title, game.title):
                raise DomainError(WRONG_TITLE)
            owner = await uow.users.get(game.owner_id)
            await uow.games.delete(game_id)
            detail = {"id": str(game_id), "owner": owner.username if owner else "?"}
            await audit(uow, self._clock, admin, "delete_game", game.title, detail)
            await uow.commit()
        return game.title


class ExportGame:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock

    async def execute(self, admin: User, game_id: UUID) -> dict[str, Any]:
        """The game as one JSON-safe bundle (no hashes, tokens or embeddings)."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            game = await _game(uow, game_id)
            world = await _world(uow, game)
            turns = await uow.turns.page(game_id, EVERYTHING, 0)
            story = await uow.story.page(game_id, EVERYTHING, 0)
            bundle: dict[str, Any] = {
                "format": EXPORT_FORMAT,
                "exported_at": self._clock().isoformat(),
                "game": game.model_dump(mode="json"),
                "state": world.state.model_dump(mode="json"),
                "content": [e.model_dump(mode="json") for e in world.registry.entries()],
                "party": [s.model_dump(mode="json") for s in world.party],
                "inventory": dict(world.inventory),
                "entities": [e.model_dump(mode="json") for e in world.entities],
                "facts": [f.model_dump(mode="json") for f in await uow.memory.facts(game_id)],
                "memory_docs": [
                    d.model_dump(mode="json") for d in await uow.memory.all_docs(game_id)
                ],
                "turns": [t.model_dump(mode="json") for t in reversed(turns)],
                "story": [b.model_dump(mode="json") for b in reversed(story)],
                "notes": [n.model_dump(mode="json") for n in await uow.notes.list(game_id)],
                "usage": [
                    r.model_dump(mode="json") for r in await uow.usage.records(game_id, EPOCH)
                ],
            }
            await audit(uow, self._clock, admin, "export_game", game.title, {"id": str(game_id)})
            await uow.commit()
        return bundle


BOTH_OR_NEITHER = "Set both models, or neither."


class SetGameModels:
    """An admin's models for one game ("" and "": back to the server's)."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        live: LiveSettings,
        choices: ModelChoices,
    ) -> None:
        self._uow_factory, self._clock = uow_factory, clock
        self._live, self._choices = live, choices

    async def execute(self, admin: User, game_id: UUID, main: str, cheap: str) -> None:
        require_admin(admin)
        main, cheap = main.strip(), cheap.strip()
        if bool(main) != bool(cheap):
            raise DomainError(BOTH_OR_NEITHER)
        async with self._uow_factory() as uow:
            before = await uow.games.get(game_id)
        if before is None:
            raise NotFoundError("game", game_id)
        saved = (before.options.main_model, before.options.cheap_model)
        for model in (main, cheap):
            if model:  # what the game has now stays allowed, even if no longer offered
                await self._choices.check(model, keep=saved)
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await uow.games.get(game_id)
            if game is None:
                raise NotFoundError("game", game_id)
            options = game.options.model_copy(update={"main_model": main, "cheap_model": cheap})
            await uow.games.set_options(game_id, options)
            detail = {
                "game": str(game_id),
                "main": main or "server's",
                "cheap": cheap or "server's",
            }
            await audit(uow, self._clock, admin, "set_game_models", game.title, detail)
            await uow.commit()
