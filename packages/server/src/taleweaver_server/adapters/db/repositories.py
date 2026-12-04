"""SQL implementations of the storage ports, over one connection (the unit of work's)."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Row, delete, func, insert, not_, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection
from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import ContentEntry, parse_entry
from taleweaver_engine.economy.rewards import RewardTables
from taleweaver_engine.registry import Registry

from taleweaver_server.domain.browse import BrowsePage, BrowseTable, cell
from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.llm import LLMUsage
from taleweaver_server.domain.memory import (
    SEARCH_DEPTH,
    Fact,
    Job,
    JobKind,
    MemoryDoc,
    fuse_ranks,
    search_words,
)
from taleweaver_server.domain.models import (
    AuditEntry,
    AuthToken,
    ChainLink,
    Game,
    GameClock,
    GameOptions,
    GameState,
    GameStatus,
    Invite,
    JobCounts,
    NewBlock,
    Note,
    PackFilesModel,
    PackSummary,
    PackVersion,
    StoredBlock,
    UsageRecord,
    User,
)
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus

from .tables import (
    audit_log,
    auth_tokens,
    entities,
    facts,
    game_content,
    game_state,
    games,
    inventory,
    invites,
    jobs,
    memory_docs,
    metadata,
    notes,
    pack_versions,
    packs,
    party_members,
    server_settings,
    story_blocks,
    turns,
    usage,
    users,
)


class SqlUsers:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, user: User) -> None:
        if await self.by_username(user.username) is not None:
            raise DomainError("username already taken")
        try:
            await self.conn.execute(insert(users).values(**user.model_dump()))
        except IntegrityError as e:  # a concurrent sign-up won the race
            raise DomainError("username already taken") from e

    async def get(self, id: UUID) -> User | None:
        row = (await self.conn.execute(select(users).where(users.c.id == id))).one_or_none()
        return User.model_validate(row._asdict()) if row else None

    async def by_username(self, username: str) -> User | None:
        query = select(users).where(func.lower(users.c.username) == username.lower())
        row = (await self.conn.execute(query)).one_or_none()
        return User.model_validate(row._asdict()) if row else None

    async def list(self) -> list[User]:
        query = select(users).order_by(func.lower(users.c.username))
        return [User.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def _set(self, id: UUID, **values: Any) -> None:
        result = await self.conn.execute(update(users).where(users.c.id == id).values(**values))
        if result.rowcount == 0:
            raise NotFoundError("user", id)

    async def set_disabled(self, id: UUID, disabled: bool) -> None:
        await self._set(id, disabled=disabled)

    async def set_password_hash(self, id: UUID, password_hash: str) -> None:
        await self._set(id, password_hash=password_hash)

    async def set_limits(self, id: UUID, daily: Decimal | None, monthly: Decimal | None) -> None:
        await self._set(id, daily_limit_usd=daily, monthly_limit_usd=monthly)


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

    async def search(
        self,
        status: GameStatus | None,
        owner_id: UUID | None,
        text: str,
        limit: int,
        offset: int,
    ) -> list[Game]:
        query = select(games)
        if status is not None:
            query = query.where(games.c.status == status.value)
        if owner_id is not None:
            query = query.where(games.c.owner_id == owner_id)
        if text.strip():
            query = query.where(
                func.lower(games.c.title).contains(text.strip().lower(), autoescape=True)
            )
        query = (
            query.order_by(games.c.last_played_at.desc(), games.c.id).limit(limit).offset(offset)
        )
        return [_game(r) for r in await self.conn.execute(query)]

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


class SqlTokens:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, token: AuthToken) -> None:
        await self.conn.execute(insert(auth_tokens).values(**token.model_dump()))

    async def by_hash(self, token_hash: str) -> AuthToken | None:
        query = select(auth_tokens).where(auth_tokens.c.token_hash == token_hash)
        row = (await self.conn.execute(query)).one_or_none()
        return AuthToken.model_validate(row._asdict()) if row else None

    async def touch(self, id: UUID, at: datetime) -> None:
        await self.conn.execute(
            update(auth_tokens).where(auth_tokens.c.id == id).values(last_used_at=at)
        )

    async def delete(self, id: UUID) -> None:
        await self.conn.execute(delete(auth_tokens).where(auth_tokens.c.id == id))

    async def delete_for_user(self, user_id: UUID) -> None:
        await self.conn.execute(delete(auth_tokens).where(auth_tokens.c.user_id == user_id))


class SqlInvites:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, invite: Invite) -> None:
        await self.conn.execute(insert(invites).values(**invite.model_dump(mode="python")))

    async def by_hash(self, code_hash: str) -> Invite | None:
        query = select(invites).where(invites.c.code_hash == code_hash)
        row = (await self.conn.execute(query)).one_or_none()
        return Invite.model_validate(row._asdict()) if row else None

    async def mark_used(self, id: UUID, user_id: UUID, at: datetime) -> None:
        result = await self.conn.execute(
            update(invites)
            .where(invites.c.id == id, invites.c.used_by.is_(None))
            .values(used_by=user_id, used_at=at)
        )
        if result.rowcount == 0:
            raise DomainError("invite already used")


class SqlUsage:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, record: UsageRecord) -> None:
        u = record.usage
        await self.conn.execute(
            insert(usage).values(
                id=record.id,
                user_id=record.user_id,
                game_id=record.game_id,
                role=record.role,
                provider=record.provider,
                model=record.model,
                input_tokens=u.input_tokens,
                output_tokens=u.output_tokens,
                cache_read_tokens=u.cache_read_tokens,
                cache_write_tokens=u.cache_write_tokens,
                cost_usd=record.cost_usd,
                created_at=record.created_at,
            )
        )

    async def _sum(self, *where: Any) -> Decimal:
        query = select(func.coalesce(func.sum(usage.c.cost_usd), 0)).where(*where)
        return Decimal((await self.conn.execute(query)).scalar_one())

    async def spent(self, user_id: UUID, since: datetime) -> Decimal:
        return await self._sum(usage.c.user_id == user_id, usage.c.created_at >= since)

    async def spent_all(self, since: datetime) -> Decimal:
        return await self._sum(usage.c.created_at >= since)

    async def records(self, game_id: UUID, since: datetime) -> list[UsageRecord]:
        query = (
            select(usage)
            .where(usage.c.game_id == game_id, usage.c.created_at >= since)
            .order_by(usage.c.created_at)
        )
        found = []
        for r in await self.conn.execute(query):
            d = r._asdict()
            tokens = LLMUsage(
                d.pop("input_tokens"),
                d.pop("output_tokens"),
                d.pop("cache_read_tokens"),
                d.pop("cache_write_tokens"),
            )
            found.append(UsageRecord(**d, usage=tokens))
        return found

    async def for_game(self, game_id: UUID) -> Decimal:
        return await self._sum(usage.c.game_id == game_id)


class SqlStory:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def last_seq(self, game_id: UUID) -> int:
        query = select(func.coalesce(func.max(story_blocks.c.seq), 0)).where(
            story_blocks.c.game_id == game_id
        )
        return int((await self.conn.execute(query)).scalar_one())

    async def append(
        self, game_id: UUID, turn: int, blocks: Sequence[NewBlock], at: datetime
    ) -> list[StoredBlock]:
        start = await self.last_seq(game_id)
        stored = [
            StoredBlock(
                game_id=game_id,
                seq=start + i,
                turn=turn,
                kind=b.kind,
                text=b.text,
                speaker=b.speaker,
                created_at=at,
                tone=b.tone,
            )
            for i, b in enumerate(blocks, 1)
        ]
        if stored:
            await self.conn.execute(insert(story_blocks), [s.model_dump() for s in stored])
        return stored

    async def after(self, game_id: UUID, after_seq: int, limit: int = 200) -> list[StoredBlock]:
        newest = (
            select(story_blocks)
            .where(story_blocks.c.game_id == game_id, story_blocks.c.seq > after_seq)
            .order_by(story_blocks.c.seq.desc())
            .limit(limit)
        )
        rows = (await self.conn.execute(newest)).all()
        return [StoredBlock.model_validate(r._asdict()) for r in reversed(rows)]

    async def page(self, game_id: UUID, limit: int, offset: int) -> list[StoredBlock]:
        query = (
            select(story_blocks)
            .where(story_blocks.c.game_id == game_id)
            .order_by(story_blocks.c.seq.desc())
            .limit(limit)
            .offset(offset)
        )
        return [StoredBlock.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def search(self, game_id: UUID, words: Sequence[str], limit: int) -> list[StoredBlock]:
        query = select(story_blocks).where(story_blocks.c.game_id == game_id)
        for word in words:
            literal = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query = query.where(story_blocks.c.text.ilike(f"%{literal}%", escape="\\"))
        query = query.order_by(story_blocks.c.seq.desc()).limit(limit)
        return [StoredBlock.model_validate(r._asdict()) for r in await self.conn.execute(query)]


def _entity_values(entity: Entity) -> dict[str, Any]:
    values = entity.model_dump(mode="json", exclude={"sheet"})
    values["game_id"] = entity.game_id
    values["sheet"] = entity.sheet.model_dump(mode="json") if entity.sheet else None
    return values


class SqlEntities:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def get(self, game_id: UUID, id: str) -> Entity | None:
        query = select(entities).where(entities.c.game_id == game_id, entities.c.id == id)
        row = (await self.conn.execute(query)).first()
        return Entity.model_validate(row._asdict()) if row else None

    async def put(self, entity: Entity) -> None:
        values = _entity_values(entity)
        upsert = pg_insert(entities).values(values)
        await self.conn.execute(
            upsert.on_conflict_do_update(
                index_elements=[entities.c.game_id, entities.c.id],
                set_={k: upsert.excluded[k] for k in values if k not in ("game_id", "id")},
            )
        )

    async def list(
        self,
        game_id: UUID,
        *,
        kinds: Collection[EntityKind] | None = None,
        status: EntityStatus | None = None,
    ) -> list[Entity]:
        query = select(entities).where(entities.c.game_id == game_id)
        if kinds is not None:
            query = query.where(entities.c.kind.in_([k.value for k in kinds]))
        if status is not None:
            query = query.where(entities.c.status == status.value)
        query = query.order_by(entities.c.created_turn, entities.c.id)
        return [Entity.model_validate(r._asdict()) for r in await self.conn.execute(query)]


def _turn_values(turn: TurnRecord) -> dict[str, Any]:
    values = turn.model_dump(mode="json")
    values["game_id"], values["created_at"] = turn.game_id, turn.created_at
    return values


class SqlTurns:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, turn: TurnRecord) -> None:
        await self.conn.execute(insert(turns).values(_turn_values(turn)))

    async def last(self, game_id: UUID) -> TurnRecord | None:
        found = await self.recent(game_id, 1)
        return found[0] if found else None

    async def recent(self, game_id: UUID, n: int) -> list[TurnRecord]:
        query = (
            select(turns).where(turns.c.game_id == game_id).order_by(turns.c.number.desc()).limit(n)
        )
        rows = (await self.conn.execute(query)).all()
        return [TurnRecord.model_validate(r._asdict()) for r in reversed(rows)]

    async def page(self, game_id: UUID, limit: int, offset: int) -> list[TurnRecord]:
        query = (
            select(turns)
            .where(turns.c.game_id == game_id)
            .order_by(turns.c.number.desc())
            .limit(limit)
            .offset(offset)
        )
        return [TurnRecord.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def set_narration(self, game_id: UUID, number: int, narration: str) -> None:
        result = await self.conn.execute(
            update(turns)
            .where(turns.c.game_id == game_id, turns.c.number == number)
            .values(narration=narration)
        )
        if result.rowcount == 0:
            raise NotFoundError("turn", number)


_DOC_COLUMNS = [c for c in memory_docs.c if c.name not in ("tsv", "embedding")]


def _fact_doc(fact: Fact) -> dict[str, Any]:
    return {
        "id": uuid4(),
        "game_id": fact.game_id,
        "kind": "fact",
        "fact_id": fact.id,
        "text": fact.text,
        "secret": fact.secret,
        "turn_from": fact.created_turn,
        "turn_to": fact.created_turn,
        "created_at": func.now(),
    }


class SqlMemory:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add_fact(self, fact: Fact) -> None:
        await self.conn.execute(insert(facts).values(fact.model_dump()))
        await self.conn.execute(insert(memory_docs).values(_fact_doc(fact)))

    async def supersede(self, game_id: UUID, fact_id: UUID, by: Fact | None) -> bool:
        current = select(facts.c.id).where(
            facts.c.id == fact_id, facts.c.game_id == game_id, facts.c.superseded_by.is_(None)
        )
        if (await self.conn.execute(current)).first() is None:
            return False
        if by is not None:
            await self.add_fact(by)
        retired_by = by.id if by is not None else fact_id  # its own id: retired, not replaced
        await self.conn.execute(
            update(facts).where(facts.c.id == fact_id).values(superseded_by=retired_by)
        )
        await self.conn.execute(delete(memory_docs).where(memory_docs.c.fact_id == fact_id))
        return True

    async def facts(self, game_id: UUID, *, subjects: Collection[str] | None = None) -> list[Fact]:
        query = select(facts).where(facts.c.game_id == game_id, facts.c.superseded_by.is_(None))
        if subjects is not None:
            query = query.where(facts.c.subject_id.in_(list(subjects)))
        query = query.order_by(facts.c.created_turn, facts.c.id)
        return [Fact.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def add_summary(self, doc: MemoryDoc) -> None:
        await self.conn.execute(insert(memory_docs).values(doc.model_dump()))

    async def summaries(self, game_id: UUID, limit: int) -> list[MemoryDoc]:
        query = (
            select(*_DOC_COLUMNS)
            .where(memory_docs.c.game_id == game_id, memory_docs.c.kind == "summary")
            .order_by(memory_docs.c.turn_to.desc(), memory_docs.c.created_at.desc())
            .limit(limit)
        )
        rows = (await self.conn.execute(query)).all()
        return [MemoryDoc.model_validate(r._asdict()) for r in reversed(rows)]

    async def all_docs(self, game_id: UUID) -> list[MemoryDoc]:
        query = (
            select(*_DOC_COLUMNS)
            .where(memory_docs.c.game_id == game_id)
            .order_by(memory_docs.c.turn_to, memory_docs.c.created_at, memory_docs.c.id)
        )
        return [MemoryDoc.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def unembedded(self, limit: int) -> list[MemoryDoc]:
        query = (
            select(*_DOC_COLUMNS)
            .where(memory_docs.c.embedding.is_(None))
            .order_by(memory_docs.c.created_at, memory_docs.c.id)
            .limit(limit)
        )
        return [MemoryDoc.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def set_embedding(self, doc_id: UUID, vector: Sequence[float]) -> None:
        await self.conn.execute(
            update(memory_docs).where(memory_docs.c.id == doc_id).values(embedding=list(vector))
        )

    async def search(
        self,
        game_id: UUID,
        text: str,
        vector: Sequence[float] | None,
        *,
        limit: int,
        secrets: bool,
    ) -> list[MemoryDoc]:
        scope = [memory_docs.c.game_id == game_id]
        if not secrets:
            scope.append(not_(memory_docs.c.secret))
        rankings: list[list[UUID]] = []
        words = search_words(text)
        if words:
            query = func.to_tsquery("simple", " | ".join(words))
            by_text = (
                select(memory_docs.c.id)
                .where(*scope, memory_docs.c.tsv.op("@@")(query))
                .order_by(func.ts_rank(memory_docs.c.tsv, query).desc(), memory_docs.c.id)
                .limit(SEARCH_DEPTH)
            )
            rankings.append([r[0] for r in await self.conn.execute(by_text)])
        if vector is not None:
            by_meaning = (
                select(memory_docs.c.id)
                .where(*scope, memory_docs.c.embedding.is_not(None))
                .order_by(memory_docs.c.embedding.cosine_distance(list(vector)))
                .limit(SEARCH_DEPTH)
            )
            rankings.append([r[0] for r in await self.conn.execute(by_meaning)])
        ids = fuse_ranks(rankings, limit)
        if not ids:
            return []
        rows = await self.conn.execute(select(*_DOC_COLUMNS).where(memory_docs.c.id.in_(ids)))
        found = {r.id: MemoryDoc.model_validate(r._asdict()) for r in rows}
        return [found[id] for id in ids if id in found]


MAX_ERROR = 200
_PENDING = ("queued", "running")


class SqlJobs:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def enqueue(  # noqa: PLR0913 - a job's whole identity and schedule
        self,
        kind: JobKind,
        game_id: UUID | None,
        key: str,
        payload: Mapping[str, Any],
        run_after: datetime,
        *,
        reschedule: bool = False,
    ) -> None:
        now = func.now()
        values = {
            "id": uuid4(),
            "kind": kind,
            "game_id": game_id,
            "key": key,
            "payload": dict(payload),
            "status": "queued",
            "attempts": 0,
            "run_after": run_after,
            "last_error": None,
            "created_at": now,
            "updated_at": now,
        }
        insert_job = pg_insert(jobs).values(values)
        # the expression must match ux_jobs_pending's (the stubs only allow plain columns)
        target: list[Any] = [jobs.c.kind, text("coalesce(game_id::text, '')"), jobs.c.key]
        pending = jobs.c.status.in_(_PENDING)
        statement = (
            insert_job.on_conflict_do_update(
                index_elements=target,
                index_where=pending,
                set_={"run_after": insert_job.excluded.run_after, "updated_at": now},
                where=jobs.c.status == "queued",
            )
            if reschedule
            else insert_job.on_conflict_do_nothing(index_elements=target, index_where=pending)
        )
        await self.conn.execute(statement)

    async def claim(self, now: datetime, stale_before: datetime) -> Job | None:
        due = (
            select(jobs.c.id)
            .where(
                or_(
                    (jobs.c.status == "queued") & (jobs.c.run_after <= now),
                    (jobs.c.status == "running") & (jobs.c.updated_at < stale_before),
                )
            )
            .order_by(jobs.c.run_after, jobs.c.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = (await self.conn.execute(due)).first()
        if row is None:
            return None
        claimed = (
            update(jobs)
            .where(jobs.c.id == row[0])
            .values(status="running", attempts=jobs.c.attempts + 1, updated_at=now)
            .returning(*jobs.c)
        )
        return Job.model_validate((await self.conn.execute(claimed)).one()._asdict())

    async def get(self, id: UUID) -> Job | None:
        row = (await self.conn.execute(select(jobs).where(jobs.c.id == id))).first()
        return Job.model_validate(row._asdict()) if row else None

    async def _set(self, id: UUID, **values: Any) -> None:
        await self.conn.execute(update(jobs).where(jobs.c.id == id).values(**values))

    async def finish(self, id: UUID, now: datetime) -> None:
        await self._set(id, status="done", updated_at=now)

    async def retry(
        self, id: UUID, run_after: datetime, error: str, now: datetime, *, refund: bool = False
    ) -> None:
        attempts = jobs.c.attempts - 1 if refund else jobs.c.attempts
        await self._set(
            id,
            status="queued",
            run_after=run_after,
            last_error=error[:MAX_ERROR],
            updated_at=now,
            attempts=attempts,
        )

    async def give_up(self, id: UUID, error: str, now: datetime) -> None:
        await self._set(id, status="failed", last_error=error[:MAX_ERROR], updated_at=now)

    async def counts(self, now: datetime) -> JobCounts:
        query = select(jobs.c.status, func.count()).group_by(jobs.c.status)
        by_status = {r[0]: r[1] for r in await self.conn.execute(query)}
        due = select(func.min(jobs.c.run_after)).where(
            jobs.c.status == "queued", jobs.c.run_after <= now
        )
        oldest = (await self.conn.execute(due)).scalar_one()
        return JobCounts(
            queued=by_status.get("queued", 0),
            running=by_status.get("running", 0),
            failed=by_status.get("failed", 0),
            oldest_queued_seconds=int((now - oldest).total_seconds()) if oldest else 0,
        )


MAX_NOTE_NUMBER = 2**31 - 1


class SqlAudit:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, entry: AuditEntry) -> None:
        await self.conn.execute(
            insert(audit_log).values(
                id=entry.id,
                at=entry.at,
                admin_id=entry.admin_id,
                action=entry.action,
                target=entry.target,
                detail=entry.detail,
            )
        )

    async def recent(self, limit: int, offset: int) -> list[AuditEntry]:
        query = (
            select(audit_log)
            .order_by(audit_log.c.at.desc(), audit_log.c.id)
            .limit(limit)
            .offset(offset)
        )
        return [AuditEntry.model_validate(r._asdict()) for r in await self.conn.execute(query)]


class SqlNotes:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add(self, game_id: UUID, text: str, at: datetime) -> Note:
        highest = select(func.coalesce(func.max(notes.c.number), 0)).where(
            notes.c.game_id == game_id
        )
        number = int((await self.conn.execute(highest)).scalar_one()) + 1
        note = Note(game_id=game_id, number=number, text=text, created_at=at)
        await self.conn.execute(insert(notes).values(note.model_dump()))
        return note

    async def list(self, game_id: UUID) -> list[Note]:
        query = select(notes).where(notes.c.game_id == game_id).order_by(notes.c.number)
        return [Note.model_validate(r._asdict()) for r in await self.conn.execute(query)]

    async def delete(self, game_id: UUID, number: int) -> bool:
        if not 0 < number <= MAX_NOTE_NUMBER:  # beyond the column's range: no such note
            return False
        result = await self.conn.execute(
            delete(notes).where(notes.c.game_id == game_id, notes.c.number == number)
        )
        return bool(result.rowcount)


class SqlBrowse:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def rows(
        self, table: BrowseTable, game_id: UUID | None, limit: int, offset: int
    ) -> BrowsePage:
        t = metadata.tables[table.name]
        query = select(*(t.c[c] for c in table.columns))
        if game_id is not None and table.scope is not None:
            query = query.where(t.c[table.scope] == game_id)
        query = query.order_by(*(t.c[c].desc() for c in table.order))
        query = query.limit(limit + 1).offset(offset)
        found = (await self.conn.execute(query)).all()
        rows = [[cell(v) for v in r] for r in found[:limit]]
        return BrowsePage(table.columns, rows, more=len(found) > limit)


class SqlSettings:
    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def all(self) -> dict[str, Any]:
        rows = await self.conn.execute(select(server_settings.c.key, server_settings.c.value))
        return {r.key: r.value for r in rows}

    async def put(self, key: str, value: Any, at: datetime, by: UUID | None) -> None:
        values = {"value": value, "updated_at": at, "updated_by": by}
        await self.conn.execute(
            pg_insert(server_settings)
            .values(key=key, **values)
            .on_conflict_do_update(index_elements=[server_settings.c.key], set_=values)
        )

    async def delete(self, key: str) -> None:
        await self.conn.execute(delete(server_settings).where(server_settings.c.key == key))
