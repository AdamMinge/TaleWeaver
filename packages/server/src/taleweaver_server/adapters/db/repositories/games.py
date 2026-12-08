"""SQL repositories: Games, their state, content, party and inventory."""

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import ContentEntry, parse_entry
from taleweaver_engine.economy.rewards import RewardTables
from taleweaver_engine.registry import Registry

from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import (
    ChainLink,
    Game,
    GameClock,
    GameFacts,
    GameOptions,
    GameSort,
    GameState,
    GameStatus,
)

from ..tables import (
    game_content,
    game_state,
    games,
    inventory,
    party_members,
    users,
)

GAME_ORDER = {
    "recent": (games.c.last_played_at.desc(), games.c.id),
    "oldest": (games.c.last_played_at, games.c.id),
    "title": (func.lower(games.c.title), games.c.id),
}


def _filtered(query: Any, status: GameStatus | None, owner_id: UUID | None, text: str) -> Any:
    if status is not None:
        query = query.where(games.c.status == status.value)
    if owner_id is not None:
        query = query.where(games.c.owner_id == owner_id)
    if text.strip():
        query = query.where(
            func.lower(games.c.title).contains(text.strip().lower(), autoescape=True)
        )
    return query


def _game_values(game: Game) -> dict[str, Any]:
    data = game.model_dump(mode="json")
    return {
        **game.model_dump(
            include={"id", "owner_id", "pack_version_id", "created_at", "last_played_at"}
        ),
        "title": game.title,
        "premise": game.premise,
        "chain": data["chain"],
        "setting": game.setting,
        "currency": game.currency,
        "rewards": data["rewards"],
        "options": options_json(game.options),
        "status": game.status.value,
    }


def options_json(options: GameOptions) -> dict[str, Any]:
    """Without defaults: an older server, whose GameOptions forbids keys it doesn't know,
    can still read every game a newer one created (a rollback stays possible)."""
    return options.model_dump(mode="json", exclude_defaults=True)


def _game(row: Row[Any]) -> Game:
    d = row._asdict()
    return Game(
        **{
            k: d[k]
            for k in (
                "id",
                "owner_id",
                "title",
                "premise",
                "pack_version_id",
                "setting",
                "currency",
                "status",
                "created_at",
                "last_played_at",
            )
        },
        chain=tuple(ChainLink.model_validate(link) for link in d["chain"]),
        rewards=RewardTables.model_validate(d["rewards"]),
        options=GameOptions.model_validate(d["options"]),
    )


def _state_values(state: GameState) -> dict[str, Any]:
    return {
        "game_id": state.game_id,
        "dice": state.dice,
        "day": state.clock.day,
        "hour": state.clock.hour,
        "location_id": state.location_id,
        "turn": state.turn,
        "coins": state.coins,
        "pending_fight": state.pending_fight,
        "haggles": state.haggles,
        "memory_next": state.memory_next,
        "memory_failures": state.memory_failures,
        "recap": state.recap,
        "recap_turn": state.recap_turn,
        "recap_shown_turn": state.recap_shown_turn,
        "luck": state.luck,
        "lucky": state.lucky,
    }


class SqlGames:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, game: Game, state: GameState) -> None:
        await self.conn.execute(insert(games).values(**_game_values(game)))
        await self.conn.execute(insert(game_state).values(**_state_values(state)))

    async def get(self, id: UUID) -> Game | None:
        row = (await self.conn.execute(select(games).where(games.c.id == id))).one_or_none()
        return _game(row) if row else None

    async def list_for_owner(self, owner_id: UUID) -> list[Game]:
        query = (
            select(games)
            .where(games.c.owner_id == owner_id)
            .order_by(games.c.last_played_at.desc())
        )
        return [_game(r) for r in await self.conn.execute(query)]

    async def get_state(self, id: UUID) -> GameState:
        query = select(game_state).where(game_state.c.game_id == id)
        row = (await self.conn.execute(query)).one_or_none()
        if row is None:
            raise NotFoundError("game", id)
        d = row._asdict()
        return GameState(
            game_id=d["game_id"],
            dice=d["dice"],
            clock=GameClock(day=d["day"], hour=d["hour"]),
            location_id=d["location_id"],
            turn=d["turn"],
            coins=d["coins"],
            pending_fight=d["pending_fight"],
            haggles=d["haggles"],
            memory_next=d["memory_next"],
            memory_failures=d["memory_failures"],
            recap=d["recap"],
            recap_turn=d["recap_turn"],
            recap_shown_turn=d["recap_shown_turn"],
            luck=d["luck"],
            lucky=d["lucky"],
        )

    async def save_state(self, state: GameState) -> None:
        values = _state_values(state)
        result = await self.conn.execute(
            update(game_state).where(game_state.c.game_id == state.game_id).values(**values)
        )
        if result.rowcount == 0:
            raise NotFoundError("game", state.game_id)

    async def touch(self, id: UUID, at: datetime) -> None:
        await self.conn.execute(update(games).where(games.c.id == id).values(last_played_at=at))

    async def set_status(self, id: UUID, status: GameStatus) -> None:
        await self.conn.execute(update(games).where(games.c.id == id).values(status=status.value))

    async def set_options(self, id: UUID, options: GameOptions) -> None:
        await self.conn.execute(
            update(games).where(games.c.id == id).values(options=options_json(options))
        )

    async def search(  # noqa: PLR0913 - the filters, the page and the order
        self,
        status: GameStatus | None,
        owner_id: UUID | None,
        text: str,
        limit: int,
        offset: int,
        *,
        sort: GameSort = "recent",
    ) -> list[Game]:
        query = _filtered(select(games), status, owner_id, text).order_by(*GAME_ORDER[sort])
        return [_game(r) for r in await self.conn.execute(query.limit(limit).offset(offset))]

    async def count(self, status: GameStatus | None, owner_id: UUID | None, text: str) -> int:
        query = _filtered(select(func.count()).select_from(games), status, owner_id, text)
        return int((await self.conn.execute(query)).scalar_one())

    async def facts(self, ids: Sequence[UUID]) -> dict[UUID, GameFacts]:
        if not ids:
            return {}
        query = (
            select(
                games.c.id,
                users.c.username,
                party_members.c.sheet["name"].astext.label("hero"),
                game_state.c.turn,
            )
            .join(users, users.c.id == games.c.owner_id)
            .join(game_state, game_state.c.game_id == games.c.id)
            .join(
                party_members,
                (party_members.c.game_id == games.c.id) & party_members.c.is_hero,
            )
            .where(games.c.id.in_(ids))
        )
        return {
            r.id: GameFacts(owner=r.username, hero=r.hero, turn=r.turn)
            for r in await self.conn.execute(query)
        }

    async def active_owners(self, since: datetime) -> int:
        query = select(func.count(games.c.owner_id.distinct())).where(
            games.c.last_played_at >= since
        )
        return int((await self.conn.execute(query)).scalar_one())

    async def delete(self, id: UUID) -> None:
        await self.conn.execute(delete(games).where(games.c.id == id))

    async def recent(self, limit: int) -> list[Game]:
        query = (
            select(games)
            .where(games.c.status != GameStatus.ARCHIVED.value)
            .order_by(games.c.last_played_at.desc())
            .limit(limit)
        )
        return [_game(r) for r in await self.conn.execute(query)]


class SqlContent:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add_snapshot(self, game_id: UUID, entries: Iterable[ContentEntry]) -> None:
        rows = [
            {
                "game_id": game_id,
                "kind": e.kind,
                "entry_id": e.id,
                "data": e.model_dump(mode="json"),
            }
            for e in entries
        ]
        if rows:
            await self.conn.execute(insert(game_content), rows)

    async def add_generated(self, game_id: UUID, entry: ContentEntry) -> None:
        data = entry.model_dump(mode="json")
        await self.conn.execute(
            pg_insert(game_content)
            .values(game_id=game_id, kind=entry.kind, entry_id=entry.id, data=data, generated=True)
            .on_conflict_do_update(
                constraint="pk_game_content", set_={"data": data, "generated": True}
            )
        )

    async def entry(self, game_id: UUID, kind: str, id: str) -> tuple[ContentEntry, bool] | None:
        query = select(game_content.c.data, game_content.c.generated).where(
            game_content.c.game_id == game_id,
            game_content.c.kind == kind,
            game_content.c.entry_id == id,
        )
        row = (await self.conn.execute(query)).first()
        return (parse_entry(row.data), row.generated) if row else None

    async def registry(self, game_id: UUID) -> Registry:
        query = (
            select(game_content.c.data)
            .where(game_content.c.game_id == game_id)
            .order_by(game_content.c.seq)
        )
        registry = Registry()
        for (data,) in await self.conn.execute(query):
            registry.add(parse_entry(data))
        return registry


class SqlParty:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(
        self, game_id: UUID, sheet: CharacterSheet, *, position: int, is_hero: bool
    ) -> None:
        await self.conn.execute(
            insert(party_members).values(
                game_id=game_id,
                character_id=sheet.id,
                position=position,
                is_hero=is_hero,
                sheet=sheet.model_dump(mode="json"),
            )
        )

    async def members(self, game_id: UUID) -> list[CharacterSheet]:
        query = (
            select(party_members.c.sheet)
            .where(party_members.c.game_id == game_id)
            .order_by(party_members.c.position)
        )
        return [CharacterSheet.model_validate(s) for (s,) in await self.conn.execute(query)]

    async def hero(self, game_id: UUID) -> CharacterSheet:
        query = select(party_members.c.sheet).where(
            party_members.c.game_id == game_id, party_members.c.is_hero
        )
        row = (await self.conn.execute(query)).first()
        if row is None:
            raise NotFoundError("hero of game", game_id)
        return CharacterSheet.model_validate(row[0])

    async def save(self, game_id: UUID, sheet: CharacterSheet) -> None:
        result = await self.conn.execute(
            update(party_members)
            .where(party_members.c.game_id == game_id, party_members.c.character_id == sheet.id)
            .values(sheet=sheet.model_dump(mode="json"))
        )
        if result.rowcount == 0:
            raise NotFoundError("party member", sheet.id)

    async def remove(self, game_id: UUID, character_id: str) -> None:
        where = (party_members.c.game_id == game_id, party_members.c.character_id == character_id)
        is_hero = (await self.conn.execute(select(party_members.c.is_hero).where(*where))).first()
        if is_hero is not None and is_hero[0]:
            raise DomainError("the hero can't leave the party")
        await self.conn.execute(delete(party_members).where(*where))


class SqlInventory:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def counts(self, game_id: UUID) -> dict[str, int]:
        query = (
            select(inventory.c.item_id, inventory.c.count)
            .where(inventory.c.game_id == game_id)
            .order_by(inventory.c.item_id)
        )
        return {item: count for item, count in await self.conn.execute(query)}

    async def change(self, game_id: UUID, item_id: str, delta: int) -> int:
        key = (inventory.c.game_id == game_id) & (inventory.c.item_id == item_id)
        current = (await self.conn.execute(select(inventory.c.count).where(key))).scalar()
        new = (current or 0) + delta
        if new < 0:
            raise DomainError(f"not enough {item_id}")
        if new == 0:
            await self.conn.execute(delete(inventory).where(key))
        elif current is None:
            await self.conn.execute(
                insert(inventory).values(game_id=game_id, item_id=item_id, count=new)
            )
        else:
            await self.conn.execute(update(inventory).where(key).values(count=new))
        return new
