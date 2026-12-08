"""In-memory implementations of the storage ports, kept honest by the contract tests."""

import asyncio
import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from types import TracebackType
from typing import Any, Self
from uuid import UUID, uuid4

from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import ContentEntry
from taleweaver_engine.registry import Registry
from taleweaver_server.domain.browse import BrowsePage, BrowseTable, cell
from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.memory import (
    SEARCH_DEPTH,
    Fact,
    Job,
    JobKind,
    JobStatus,
    MemoryDoc,
    fuse_ranks,
    search_words,
)
from taleweaver_server.domain.models import (
    AuditEntry,
    AuthToken,
    Game,
    GameFacts,
    GameOptions,
    GameSort,
    GameState,
    GameStatus,
    Invite,
    JobCounts,
    NewBlock,
    Note,
    PackSummary,
    PackVersion,
    StoredBlock,
    UsageRecord,
    User,
    UserRole,
    UserSort,
)
from taleweaver_server.domain.pictures import (
    Picture,
    PictureData,
    PictureKind,
    PictureRequest,
    check_one_owner,
)
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.ports import UnitOfWorkFactory
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus


@dataclass
class MemoryData:
    users: dict[UUID, User] = field(default_factory=dict)
    versions: dict[UUID, PackVersion] = field(default_factory=dict)
    games: dict[UUID, Game] = field(default_factory=dict)
    states: dict[UUID, GameState] = field(default_factory=dict)
    content: dict[UUID, dict[tuple[str, str], ContentEntry]] = field(default_factory=dict)
    generated: dict[UUID, dict[tuple[str, str], bool]] = field(default_factory=dict)
    party: dict[UUID, dict[str, tuple[int, bool, CharacterSheet]]] = field(default_factory=dict)
    inventory: dict[UUID, dict[str, int]] = field(default_factory=dict)
    tokens: dict[UUID, AuthToken] = field(default_factory=dict)
    invites: dict[UUID, Invite] = field(default_factory=dict)
    usage: dict[UUID, UsageRecord] = field(default_factory=dict)
    story: dict[UUID, dict[int, StoredBlock]] = field(default_factory=dict)
    entities: dict[UUID, dict[str, Entity]] = field(default_factory=dict)
    turns: dict[UUID, dict[int, TurnRecord]] = field(default_factory=dict)
    facts: dict[UUID, dict[UUID, Fact]] = field(default_factory=dict)
    docs: dict[UUID, dict[UUID, MemoryDoc]] = field(default_factory=dict)
    embeddings: dict[UUID, tuple[float, ...]] = field(default_factory=dict)
    jobs: dict[UUID, Job] = field(default_factory=dict)
    notes: dict[UUID, dict[int, Note]] = field(default_factory=dict)
    audit: dict[UUID, AuditEntry] = field(default_factory=dict)
    settings: dict[str, Any] = field(default_factory=dict)
    pictures: dict[str, PictureData] = field(default_factory=dict)
    # Single-field user updates, applied at commit onto the newest row (like SQL's UPDATE).
    user_patches: list[tuple[UUID, dict[str, Any]]] = field(default_factory=list)

    def clone(self) -> "MemoryData":
        """A copy whose containers are new (the values are immutable models)."""
        return MemoryData(
            users=dict(self.users),
            versions=dict(self.versions),
            games=dict(self.games),
            states=dict(self.states),
            content={k: dict(v) for k, v in self.content.items()},
            generated={k: dict(v) for k, v in self.generated.items()},
            party={k: dict(v) for k, v in self.party.items()},
            inventory={k: dict(v) for k, v in self.inventory.items()},
            tokens=dict(self.tokens),
            invites=dict(self.invites),
            usage=dict(self.usage),
            story={k: dict(v) for k, v in self.story.items()},
            entities={k: dict(v) for k, v in self.entities.items()},
            turns={k: dict(v) for k, v in self.turns.items()},
            facts={k: dict(v) for k, v in self.facts.items()},
            docs={k: dict(v) for k, v in self.docs.items()},
            embeddings=dict(self.embeddings),
            jobs=dict(self.jobs),
            notes={k: dict(v) for k, v in self.notes.items()},
            audit=dict(self.audit),
            settings=dict(self.settings),
            pictures=dict(self.pictures),
            user_patches=list(self.user_patches),
        )


FLAT = (
    "users",
    "versions",
    "games",
    "states",
    "tokens",
    "invites",
    "usage",
    "embeddings",
    "jobs",
    "audit",
    "settings",
    "pictures",
)
NESTED = (
    "content",
    "generated",
    "party",
    "inventory",
    "story",
    "entities",
    "turns",
    "facts",
    "docs",
    "notes",
)


def merge(store: MemoryData, base: MemoryData, work: MemoryData) -> None:
    """Apply only what this unit of work changed (key by key), like rows in Postgres."""
    patches = work.user_patches[len(base.user_patches) :]
    patched = {id for id, _ in patches}
    for name in FLAT:
        target, before, after = getattr(store, name), getattr(base, name), getattr(work, name)
        for key in before.keys() - after.keys():
            target.pop(key, None)
        for key, value in after.items():
            if name == "users" and key in patched:
                continue  # its fields are patched below, onto the newest row
            if key not in before or before[key] != value:
                target[key] = value
    for id, fields in patches:
        store.users[id] = store.users[id].model_copy(update=fields)
    store.user_patches = []
    for name in NESTED:
        target, before, after = getattr(store, name), getattr(base, name), getattr(work, name)
        for game_id in before.keys() | after.keys():
            old, new = before.get(game_id, {}), after.get(game_id, {})
            rows = target.setdefault(game_id, {})
            for key in old.keys() - new.keys():
                rows.pop(key, None)
            for key, value in new.items():
                if key not in old or old[key] != value:
                    rows[key] = value
            if not rows:
                target.pop(game_id)


@dataclass
class MemoryStore:
    data: MemoryData = field(default_factory=MemoryData)
    locks: dict[str, asyncio.Lock] = field(default_factory=dict)


class MemoryUsers:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, user: User) -> None:
        if await self.by_username(user.username) is not None:
            raise DomainError("username already taken")
        self.d.users[user.id] = user

    async def get(self, id: UUID) -> User | None:
        return self.d.users.get(id)

    def _found(self, text: str, role: UserRole | None) -> list[User]:
        wanted = text.lower()
        return [
            u
            for u in self.d.users.values()
            if wanted in u.username.lower() and (role is None or u.role == role)
        ]

    async def search(
        self, text: str, role: UserRole | None, sort: UserSort, limit: int, offset: int
    ) -> list[User]:
        found = self._found(text, role)
        if sort == "name":
            found.sort(key=lambda u: u.username.lower())
        else:
            found.sort(key=lambda u: (u.created_at, u.username.lower()), reverse=sort == "newest")
        return found[offset : offset + limit]

    async def count(self, text: str, role: UserRole | None) -> int:
        return len(self._found(text, role))

    async def delete(self, id: UUID) -> None:
        d = self.d
        if any(e.admin_id == id for e in d.audit.values()):
            raise DomainError("someone in the audit log stays: disable them instead")
        for game_id in [g.id for g in d.games.values() if g.owner_id == id]:
            await MemoryGames(d).delete(game_id)
        for token_id in [k for k, tok in d.tokens.items() if tok.user_id == id]:
            del d.tokens[token_id]
        for invite_id, invite in list(d.invites.items()):
            if invite.created_by == id:
                del d.invites[invite_id]
            elif invite.used_by == id:
                d.invites[invite_id] = invite.model_copy(update={"used_by": None})
        for record_id in [k for k, r in d.usage.items() if r.user_id == id]:
            del d.usage[record_id]
        d.users.pop(id, None)

    async def list(self) -> list[User]:
        return sorted(self.d.users.values(), key=lambda u: u.username.lower())

    def _patch(self, id: UUID, **fields: Any) -> None:
        if id not in self.d.users:
            raise NotFoundError("user", id)
        self.d.users[id] = self.d.users[id].model_copy(update=fields)
        self.d.user_patches.append((id, fields))

    async def set_disabled(self, id: UUID, disabled: bool) -> None:
        self._patch(id, disabled=disabled)

    async def set_role(self, id: UUID, role: UserRole) -> None:
        self._patch(id, role=role)

    async def set_password_hash(self, id: UUID, password_hash: str) -> None:
        self._patch(id, password_hash=password_hash)

    async def set_limits(self, id: UUID, daily: Decimal | None, monthly: Decimal | None) -> None:
        self._patch(id, daily_limit_usd=daily, monthly_limit_usd=monthly)

    async def by_username(self, username: str) -> User | None:
        return next(
            (u for u in self.d.users.values() if u.username.lower() == username.lower()), None
        )


class MemoryPacks:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    def _of(self, pack_id: str) -> list[PackVersion]:
        return sorted(
            (v for v in self.d.versions.values() if v.pack_id == pack_id), key=lambda v: v.revision
        )

    async def add_version(self, version: PackVersion) -> None:
        self.d.versions[version.id] = version

    async def get_version(self, id: UUID) -> PackVersion | None:
        return self.d.versions.get(id)

    async def latest_published(self, pack_id: str) -> PackVersion | None:
        published = [v for v in self._of(pack_id) if v.published]
        return published[-1] if published else None

    async def next_revision(self, pack_id: str) -> int:
        versions = self._of(pack_id)
        return versions[-1].revision + 1 if versions else 1

    async def versions(self, pack_id: str | None) -> list[PackVersion]:
        found = [v for v in self.d.versions.values() if pack_id is None or v.pack_id == pack_id]
        return sorted(found, key=lambda v: (v.pack_id, -v.revision))

    async def set_published(self, id: UUID, name: str, description: str) -> None:
        if id not in self.d.versions:
            raise NotFoundError("pack version", id)
        update = {"published": True, "name": name, "description": description}
        self.d.versions[id] = self.d.versions[id].model_copy(update=update)

    async def delete_draft(self, id: UUID) -> bool:
        found = self.d.versions.get(id)
        if found is None or found.published:
            return False
        del self.d.versions[id]
        return True

    async def list_packs(self) -> list[PackSummary]:
        ids = sorted({v.pack_id for v in self.d.versions.values() if v.published})
        out = []
        for pack_id in ids:
            latest = [v for v in self._of(pack_id) if v.published][-1]
            out.append(
                PackSummary(
                    pack_id=pack_id,
                    name=latest.name,
                    description=latest.description,
                    builtin=latest.builtin,
                    latest_revision=latest.revision,
                )
            )
        return out


class MemoryGames:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, game: Game, state: GameState) -> None:
        self.d.games[game.id] = game
        self.d.states[game.id] = state

    async def get(self, id: UUID) -> Game | None:
        return self.d.games.get(id)

    async def list_for_owner(self, owner_id: UUID) -> list[Game]:
        mine = [g for g in self.d.games.values() if g.owner_id == owner_id]
        return sorted(mine, key=lambda g: g.last_played_at, reverse=True)

    async def get_state(self, id: UUID) -> GameState:
        if id not in self.d.states:
            raise NotFoundError("game", id)
        return self.d.states[id]

    async def save_state(self, state: GameState) -> None:
        await self.get_state(state.game_id)
        self.d.states[state.game_id] = state

    async def touch(self, id: UUID, at: datetime) -> None:
        self.d.games[id] = self.d.games[id].model_copy(update={"last_played_at": at})

    def _found(self, status: GameStatus | None, owner_id: UUID | None, text: str) -> list[Game]:
        wanted = text.strip().lower()
        return [
            g
            for g in self.d.games.values()
            if (status is None or g.status == status)
            and (owner_id is None or g.owner_id == owner_id)
            and wanted in g.title.lower()
        ]

    async def search(
        self,
        status: GameStatus | None,
        owner_id: UUID | None,
        text: str,
        limit: int,
        offset: int,
        *,
        sort: GameSort = "recent",
    ) -> list[Game]:
        found = self._found(status, owner_id, text)
        if sort == "title":
            found.sort(key=lambda g: (g.title.lower(), str(g.id)))
        elif sort == "oldest":
            found.sort(key=lambda g: (g.last_played_at, str(g.id)))
        else:
            found.sort(key=lambda g: (g.last_played_at, str(g.id)), reverse=True)
        return found[offset : offset + limit]

    async def count(self, status: GameStatus | None, owner_id: UUID | None, text: str) -> int:
        return len(self._found(status, owner_id, text))

    async def facts(self, ids: Sequence[UUID]) -> dict[UUID, GameFacts]:
        found = {}
        for id in ids:
            g = self.d.games.get(id)
            if g is None:
                continue
            owner = self.d.users.get(g.owner_id)
            hero = next(s for _, is_hero, s in self.d.party.get(id, {}).values() if is_hero)
            found[id] = GameFacts(
                owner=owner.username if owner else "?",
                hero=hero.name,
                turn=self.d.states[id].turn,
            )
        return found

    async def active_owners(self, since: datetime) -> int:
        return len({g.owner_id for g in self.d.games.values() if g.last_played_at >= since})

    async def delete(self, id: UUID) -> None:
        d = self.d
        d.games.pop(id, None)
        d.states.pop(id, None)
        for nested in (
            d.content,
            d.generated,
            d.party,
            d.inventory,
            d.story,
            d.entities,
            d.turns,
            d.facts,
            d.notes,
        ):
            nested.pop(id, None)
        for doc in d.docs.pop(id, {}).values():
            d.embeddings.pop(doc.id, None)
        for job_id in [j.id for j in d.jobs.values() if j.game_id == id]:
            d.jobs.pop(job_id)
        for key in [k for k, (p, _) in d.pictures.items() if p.game_id == id]:
            d.pictures.pop(key)
        for key, record in list(d.usage.items()):
            if record.game_id == id:
                d.usage[key] = record.model_copy(update={"game_id": None})

    async def recent(self, limit: int) -> list[Game]:
        live = [g for g in self.d.games.values() if g.status != GameStatus.ARCHIVED]
        return sorted(live, key=lambda g: g.last_played_at, reverse=True)[:limit]

    async def set_status(self, id: UUID, status: GameStatus) -> None:
        self.d.games[id] = self.d.games[id].model_copy(update={"status": status})

    async def set_options(self, id: UUID, options: GameOptions) -> None:
        self.d.games[id] = self.d.games[id].model_copy(update={"options": options})


class MemoryContent:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add_snapshot(self, game_id: UUID, entries: Iterable[ContentEntry]) -> None:
        bucket = self.d.content.setdefault(game_id, {})
        for entry in entries:
            bucket[(entry.kind, entry.id)] = entry

    async def add_generated(self, game_id: UUID, entry: ContentEntry) -> None:
        self.d.content.setdefault(game_id, {})[(entry.kind, entry.id)] = entry
        self.d.generated.setdefault(game_id, {})[(entry.kind, entry.id)] = True

    async def entry(self, game_id: UUID, kind: str, id: str) -> tuple[ContentEntry, bool] | None:
        found = self.d.content.get(game_id, {}).get((kind, id))
        if found is None:
            return None
        return found, self.d.generated.get(game_id, {}).get((kind, id), False)

    async def registry(self, game_id: UUID) -> Registry:
        registry = Registry()
        for entry in self.d.content.get(game_id, {}).values():
            registry.add(entry)
        return registry


class MemoryParty:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(
        self, game_id: UUID, sheet: CharacterSheet, *, position: int, is_hero: bool
    ) -> None:
        self.d.party.setdefault(game_id, {})[sheet.id] = (position, is_hero, sheet)

    async def members(self, game_id: UUID) -> list[CharacterSheet]:
        rows = sorted(self.d.party.get(game_id, {}).values(), key=lambda r: r[0])
        return [sheet for _, _, sheet in rows]

    async def hero(self, game_id: UUID) -> CharacterSheet:
        for _, is_hero, sheet in self.d.party.get(game_id, {}).values():
            if is_hero:
                return sheet
        raise NotFoundError("hero of game", game_id)

    async def save(self, game_id: UUID, sheet: CharacterSheet) -> None:
        members = self.d.party.get(game_id, {})
        if sheet.id not in members:
            raise NotFoundError("party member", sheet.id)
        position, is_hero, _ = members[sheet.id]
        members[sheet.id] = (position, is_hero, sheet)

    async def remove(self, game_id: UUID, character_id: str) -> None:
        members = self.d.party.get(game_id, {})
        if character_id in members and members[character_id][1]:
            raise DomainError("the hero can't leave the party")
        members.pop(character_id, None)


class MemoryInventory:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def counts(self, game_id: UUID) -> dict[str, int]:
        return dict(sorted(self.d.inventory.get(game_id, {}).items()))

    async def change(self, game_id: UUID, item_id: str, delta: int) -> int:
        bag = self.d.inventory.setdefault(game_id, {})
        new = bag.get(item_id, 0) + delta
        if new < 0:
            raise DomainError(f"not enough {item_id}")
        if new == 0:
            bag.pop(item_id, None)
        else:
            bag[item_id] = new
        return new


class MemoryTokens:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, token: AuthToken) -> None:
        self.d.tokens[token.id] = token

    async def by_hash(self, token_hash: str) -> AuthToken | None:
        return next((t for t in self.d.tokens.values() if t.token_hash == token_hash), None)

    async def touch(self, id: UUID, at: datetime) -> None:
        if id in self.d.tokens:
            self.d.tokens[id] = self.d.tokens[id].model_copy(update={"last_used_at": at})

    async def delete(self, id: UUID) -> None:
        self.d.tokens.pop(id, None)

    async def delete_for_user(self, user_id: UUID) -> None:
        for id in [i for i, t in self.d.tokens.items() if t.user_id == user_id]:
            del self.d.tokens[id]


class MemoryInvites:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, invite: Invite) -> None:
        self.d.invites[invite.id] = invite

    async def by_hash(self, code_hash: str) -> Invite | None:
        return next((i for i in self.d.invites.values() if i.code_hash == code_hash), None)

    async def mark_used(self, id: UUID, user_id: UUID, at: datetime) -> None:
        invite = self.d.invites.get(id)
        if invite is None or invite.used_by is not None:
            raise DomainError("invite already used")
        self.d.invites[id] = invite.model_copy(update={"used_by": user_id, "used_at": at})

    async def open(self, now: datetime) -> list[Invite]:
        found = [i for i in self.d.invites.values() if i.used_at is None and i.expires_at > now]
        return sorted(found, key=lambda i: (i.created_at, str(i.id)), reverse=True)

    async def revoke(self, id: UUID) -> bool:
        invite = self.d.invites.get(id)
        if invite is None or invite.used_at is not None:
            return False
        del self.d.invites[id]
        return True


class MemoryUsage:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, record: UsageRecord) -> None:
        self.d.usage[record.id] = record

    async def spent(self, user_id: UUID, since: datetime) -> Decimal:
        return sum(
            (
                r.cost_usd
                for r in self.d.usage.values()
                if r.user_id == user_id and r.created_at >= since
            ),
            Decimal(0),
        )

    async def spent_all(self, since: datetime) -> Decimal:
        return sum((r.cost_usd for r in self.d.usage.values() if r.created_at >= since), Decimal(0))

    async def for_game(self, game_id: UUID) -> Decimal:
        return sum((r.cost_usd for r in self.d.usage.values() if r.game_id == game_id), Decimal(0))

    def _since(self, since: datetime) -> list[UsageRecord]:
        return [r for r in self.d.usage.values() if r.created_at >= since]

    async def spent_by_user(self, user_ids: Sequence[UUID], since: datetime) -> dict[UUID, Decimal]:
        totals: dict[UUID, Decimal] = {}
        for r in self._since(since):
            if r.user_id in user_ids:
                totals[r.user_id] = totals.get(r.user_id, Decimal(0)) + r.cost_usd
        return totals

    async def daily(self, since: datetime, user_id: UUID | None = None) -> dict[date, Decimal]:
        totals: dict[date, Decimal] = {}
        for r in self._since(since):
            if user_id is None or r.user_id == user_id:
                day = r.created_at.astimezone(UTC).date()
                totals[day] = totals.get(day, Decimal(0)) + r.cost_usd
        return dict(sorted(totals.items()))

    async def top_users(self, since: datetime, limit: int) -> list[tuple[UUID, Decimal]]:
        totals = await self.spent_by_user(list({r.user_id for r in self._since(since)}), since)
        return sorted(totals.items(), key=lambda kv: (-kv[1], str(kv[0])))[:limit]

    async def records(self, game_id: UUID, since: datetime) -> list[UsageRecord]:
        found = [r for r in self.d.usage.values() if r.game_id == game_id and r.created_at >= since]
        return sorted(found, key=lambda r: r.created_at)


class MemoryStory:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def last_seq(self, game_id: UUID) -> int:
        return max(self.d.story.get(game_id, {}), default=0)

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
                speaker_ref=b.speaker_ref,
                roll=b.roll,
            )
            for i, b in enumerate(blocks, 1)
        ]
        bucket = self.d.story.setdefault(game_id, {})
        for block in stored:
            bucket[block.seq] = block
        return stored

    async def page(self, game_id: UUID, limit: int, offset: int) -> list[StoredBlock]:
        newest = sorted(self.d.story.get(game_id, {}).values(), key=lambda b: -(b.seq or 0))
        return newest[offset : offset + limit]

    async def after(self, game_id: UUID, after_seq: int, limit: int = 200) -> list[StoredBlock]:
        later = sorted(
            (b for seq, b in self.d.story.get(game_id, {}).items() if seq > after_seq),
            key=lambda b: b.seq,
        )
        return later[-limit:] if limit else []

    async def search(self, game_id: UUID, words: Sequence[str], limit: int) -> list[StoredBlock]:
        hits = [
            b
            for b in self.d.story.get(game_id, {}).values()
            if all(w.lower() in b.text.lower() for w in words)
        ]
        return sorted(hits, key=lambda b: -b.seq)[:limit]


class MemoryEntities:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def get(self, game_id: UUID, id: str) -> Entity | None:
        return self.d.entities.get(game_id, {}).get(id)

    async def put(self, entity: Entity) -> None:
        self.d.entities.setdefault(entity.game_id, {})[entity.id] = entity

    async def list(
        self,
        game_id: UUID,
        *,
        kinds: Collection[EntityKind] | None = None,
        status: EntityStatus | None = None,
    ) -> list[Entity]:
        found = [
            e
            for e in self.d.entities.get(game_id, {}).values()
            if (kinds is None or e.kind in kinds) and (status is None or e.status == status)
        ]
        return sorted(found, key=lambda e: (e.created_turn, e.id))


class MemoryTurns:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, turn: TurnRecord) -> None:
        bucket = self.d.turns.setdefault(turn.game_id, {})
        if turn.number in bucket:
            raise DomainError(f"turn {turn.number} is already recorded")
        bucket[turn.number] = turn

    async def last(self, game_id: UUID) -> TurnRecord | None:
        found = await self.recent(game_id, 1)
        return found[0] if found else None

    async def recent(self, game_id: UUID, n: int) -> list[TurnRecord]:
        ordered = sorted(self.d.turns.get(game_id, {}).values(), key=lambda t: t.number)
        return ordered[-n:] if n > 0 else []

    async def page(self, game_id: UUID, limit: int, offset: int) -> list[TurnRecord]:
        newest = sorted(self.d.turns.get(game_id, {}).values(), key=lambda t: -t.number)
        return newest[offset : offset + limit]

    async def set_narration(self, game_id: UUID, number: int, narration: str) -> None:
        bucket = self.d.turns.get(game_id, {})
        if number not in bucket:
            raise NotFoundError("turn", number)
        bucket[number] = bucket[number].model_copy(update={"narration": narration})


class MemoryMemory:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add_fact(self, fact: Fact) -> None:
        self.d.facts.setdefault(fact.game_id, {})[fact.id] = fact
        doc = MemoryDoc(
            id=uuid4(),
            game_id=fact.game_id,
            kind="fact",
            fact_id=fact.id,
            text=fact.text,
            secret=fact.secret,
            turn_from=fact.created_turn,
            turn_to=fact.created_turn,
            created_at=datetime.now(UTC),
        )
        self.d.docs.setdefault(fact.game_id, {})[doc.id] = doc

    async def supersede(self, game_id: UUID, fact_id: UUID, by: Fact | None) -> bool:
        current = self.d.facts.get(game_id, {}).get(fact_id)
        if current is None or current.superseded_by is not None:
            return False
        if by is not None:
            await self.add_fact(by)
        retired_by = by.id if by is not None else fact_id
        self.d.facts[game_id][fact_id] = current.model_copy(update={"superseded_by": retired_by})
        docs = self.d.docs.get(game_id, {})
        for doc_id in [i for i, d in docs.items() if d.fact_id == fact_id]:
            del docs[doc_id]
            self.d.embeddings.pop(doc_id, None)
        return True

    async def facts(self, game_id: UUID, *, subjects: Collection[str] | None = None) -> list[Fact]:
        found = [
            f
            for f in self.d.facts.get(game_id, {}).values()
            if f.superseded_by is None and (subjects is None or f.subject_id in subjects)
        ]
        return sorted(found, key=lambda f: (f.created_turn, str(f.id)))

    async def add_summary(self, doc: MemoryDoc) -> None:
        self.d.docs.setdefault(doc.game_id, {})[doc.id] = doc

    async def summaries(self, game_id: UUID, limit: int) -> list[MemoryDoc]:
        found = [d for d in self.d.docs.get(game_id, {}).values() if d.kind == "summary"]
        found.sort(key=lambda d: (d.turn_to, d.created_at))
        return found[-limit:] if limit > 0 else []

    async def all_docs(self, game_id: UUID) -> list[MemoryDoc]:
        docs = list(self.d.docs.get(game_id, {}).values())
        return sorted(docs, key=lambda d: (d.turn_to, d.created_at, str(d.id)))

    async def unembedded(self, limit: int) -> list[MemoryDoc]:
        found = [
            d
            for docs in self.d.docs.values()
            for d in docs.values()
            if d.id not in self.d.embeddings
        ]
        return sorted(found, key=lambda d: (d.created_at, str(d.id)))[:limit]

    async def set_embedding(self, doc_id: UUID, vector: Sequence[float]) -> None:
        self.d.embeddings[doc_id] = tuple(vector)

    async def search(
        self,
        game_id: UUID,
        text: str,
        vector: Sequence[float] | None,
        *,
        limit: int,
        secrets: bool,
    ) -> list[MemoryDoc]:
        docs = [d for d in self.d.docs.get(game_id, {}).values() if secrets or not d.secret]
        rankings: list[list[UUID]] = []
        words = set(search_words(text))
        if words:
            scored = [(len(words & set(search_words(d.text))), d) for d in docs]
            hits = sorted((x for x in scored if x[0] > 0), key=lambda x: (-x[0], str(x[1].id)))
            rankings.append([d.id for _, d in hits[:SEARCH_DEPTH]])
        if vector is not None:
            near = [
                (sum(a * b for a, b in zip(vector, self.d.embeddings[d.id], strict=True)), d)
                for d in docs
                if d.id in self.d.embeddings
            ]
            near.sort(key=lambda x: -x[0])
            rankings.append([d.id for _, d in near[:SEARCH_DEPTH]])
        by_id = {d.id: d for d in docs}
        return [by_id[i] for i in fuse_ranks(rankings, limit)]


class MemoryJobs:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    def _pending(self, kind: str, game_id: UUID | None, key: str) -> Job | None:
        return next(
            (
                j
                for j in self.d.jobs.values()
                if (j.kind, j.game_id, j.key) == (kind, game_id, key)
                and j.status in ("queued", "running")
            ),
            None,
        )

    async def enqueue(
        self,
        kind: JobKind,
        game_id: UUID | None,
        key: str,
        payload: Mapping[str, Any],
        run_after: datetime,
        *,
        reschedule: bool = False,
        priority: int = 0,
    ) -> None:
        pending = self._pending(kind, game_id, key)
        if pending is not None:
            if pending.status == "queued":
                update: dict[str, Any] = {"priority": min(pending.priority, priority)}
                if reschedule:
                    update["run_after"] = run_after
                self.d.jobs[pending.id] = pending.model_copy(update=update)
            return
        now = datetime.now(UTC)
        job = Job(
            id=uuid4(),
            kind=kind,
            game_id=game_id,
            key=key,
            payload=dict(payload),
            status="queued",
            attempts=0,
            run_after=run_after,
            last_error=None,
            created_at=now,
            updated_at=now,
            priority=priority,
        )
        self.d.jobs[job.id] = job

    async def claim(
        self, now: datetime, stale_before: datetime, kinds: Collection[JobKind] | None = None
    ) -> Job | None:
        due = [
            j
            for j in self.d.jobs.values()
            if (kinds is None or j.kind in kinds)
            and (
                (j.status == "queued" and j.run_after <= now)
                or (j.status == "running" and j.updated_at < stale_before)
            )
        ]
        if not due:
            return None
        job = min(due, key=lambda j: (j.priority, j.run_after, j.created_at))
        claimed = job.model_copy(
            update={"status": "running", "attempts": job.attempts + 1, "updated_at": now}
        )
        self.d.jobs[job.id] = claimed
        return claimed

    async def get(self, id: UUID) -> Job | None:
        return self.d.jobs.get(id)

    async def cancel_queued(self, kind: JobKind, key_prefix: str, min_priority: int) -> int:
        gone = [
            j.id
            for j in self.d.jobs.values()
            if j.kind == kind
            and j.status == "queued"
            and j.key.startswith(key_prefix)
            and j.priority >= min_priority
        ]
        for id in gone:
            del self.d.jobs[id]
        return len(gone)

    async def unfinished(self, kind: JobKind, key_prefix: str) -> list[str]:
        return sorted(
            j.key
            for j in self.d.jobs.values()
            if j.kind == kind and j.status in {"queued", "running"} and j.key.startswith(key_prefix)
        )

    async def failed(self, kind: JobKind, key_prefix: str) -> list[Job]:
        newest: dict[str, Job] = {}
        for j in self.d.jobs.values():
            mine = j.kind == kind and j.key.startswith(key_prefix)
            if mine and (j.key not in newest or j.created_at >= newest[j.key].created_at):
                newest[j.key] = j
        return [j for _, j in sorted(newest.items()) if j.status == "failed"]

    def _set(self, id: UUID, **values: Any) -> None:
        self.d.jobs[id] = self.d.jobs[id].model_copy(update=values)

    def _matching(self, status: JobStatus | None, kind: JobKind | None) -> list[Job]:
        return [
            j
            for j in self.d.jobs.values()
            if (status is None or j.status == status) and (kind is None or j.kind == kind)
        ]

    async def page(
        self, status: JobStatus | None, kind: JobKind | None, limit: int, offset: int
    ) -> list[Job]:
        found = sorted(
            self._matching(status, kind), key=lambda j: (j.created_at, str(j.id)), reverse=True
        )
        return found[offset : offset + limit]

    async def count(self, status: JobStatus | None, kind: JobKind | None) -> int:
        return len(self._matching(status, kind))

    async def requeue(self, id: UUID, now: datetime) -> bool:
        job = self.d.jobs.get(id)
        if job is None or job.status != "failed" or self._pending(job.kind, job.game_id, job.key):
            return False
        self._set(id, status="queued", attempts=0, run_after=now, updated_at=now)
        return True

    async def remove(self, id: UUID) -> bool:
        job = self.d.jobs.get(id)
        if job is None or job.status != "queued":
            return False
        del self.d.jobs[id]
        return True

    async def finish(self, id: UUID, now: datetime) -> None:
        self._set(id, status="done", updated_at=now)

    async def retry(
        self, id: UUID, run_after: datetime, error: str, now: datetime, *, refund: bool = False
    ) -> None:
        attempts = self.d.jobs[id].attempts - (1 if refund else 0)
        self._set(
            id,
            status="queued",
            run_after=run_after,
            last_error=error[:200],
            updated_at=now,
            attempts=attempts,
        )

    async def counts(self, now: datetime) -> JobCounts:
        listed = list(self.d.jobs.values())
        queued = [j for j in listed if j.status == "queued"]
        oldest = min((j.run_after for j in queued if j.run_after <= now), default=None)
        return JobCounts(
            queued=len(queued),
            running=sum(j.status == "running" for j in listed),
            failed=sum(j.status == "failed" for j in listed),
            oldest_queued_seconds=max(0, int((now - oldest).total_seconds())) if oldest else 0,
        )

    async def give_up(self, id: UUID, error: str, now: datetime) -> None:
        self._set(id, status="failed", last_error=error[:200], updated_at=now)


class MemoryPictures:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def get(self, key: str) -> PictureData | None:
        return self.d.pictures.get(key)

    async def info(self, key: str) -> Picture | None:
        found = self.d.pictures.get(key)
        return found[0] if found else None

    async def put(self, picture: Picture, data: bytes) -> None:
        check_one_owner(picture)
        self.d.pictures[picture.key] = (picture, data)

    async def for_pack(self, pack_id: str, kind: PictureKind | None) -> list[Picture]:
        found = [
            p
            for p, _ in self.d.pictures.values()
            if p.pack_id == pack_id and (kind is None or p.kind == kind)
        ]
        return sorted(found, key=lambda p: p.key)

    async def for_game(self, game_id: UUID) -> list[Picture]:
        return sorted(
            (p for p, _ in self.d.pictures.values() if p.game_id == game_id), key=lambda p: p.key
        )


class MemoryNotes:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, game_id: UUID, text: str, at: datetime) -> Note:
        bucket = self.d.notes.setdefault(game_id, {})
        note = Note(game_id=game_id, number=max(bucket, default=0) + 1, text=text, created_at=at)
        bucket[note.number] = note
        return note

    async def list(self, game_id: UUID) -> list[Note]:
        return [n for _, n in sorted(self.d.notes.get(game_id, {}).items())]

    async def delete(self, game_id: UUID, number: int) -> bool:
        if not 0 < number <= 2**31 - 1:
            return False
        return self.d.notes.get(game_id, {}).pop(number, None) is not None


class MemoryAudit:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def add(self, entry: AuditEntry) -> None:
        self.d.audit[entry.id] = entry

    async def count(self) -> int:
        return len(self.d.audit)

    async def recent(self, limit: int, offset: int) -> list[AuditEntry]:
        ordered = sorted(self.d.audit.values(), key=lambda e: (-e.at.timestamp(), str(e.id)))
        return ordered[offset : offset + limit]


def _newest(value: Any) -> tuple[int, Any]:
    """A sort key for one column's values (None sorts last when newest come first)."""
    return (0, 0) if value is None else (1, value)


class MemoryBrowse:
    """The data browser over the in-memory models, row by row as the SQL tables hold them."""

    def __init__(self, d: MemoryData) -> None:
        self.d = d

    def _dicts(self, name: str) -> list[dict[str, Any]]:
        d = self.d
        flat = {
            "users": d.users,
            "games": d.games,
            "jobs": d.jobs,
            "invites": d.invites,
            "audit_log": d.audit,
        }
        if name in flat:
            return [m.model_dump() for m in flat[name].values()]
        if name == "game_state":
            return [
                s.model_dump() | {"day": s.clock.day, "hour": s.clock.hour}
                for s in d.states.values()
            ]
        if name == "usage":
            return [
                r.model_dump(exclude={"usage"})
                | {
                    "input_tokens": r.usage.input_tokens,
                    "output_tokens": r.usage.output_tokens,
                    "cache_read_tokens": r.usage.cache_read_tokens,
                    "cache_write_tokens": r.usage.cache_write_tokens,
                }
                for r in d.usage.values()
            ]
        if name == "party_members":
            return [
                {
                    "game_id": g,
                    "character_id": cid,
                    "position": pos,
                    "is_hero": hero,
                    "sheet": sheet.model_dump(mode="json"),
                }
                for g, members in d.party.items()
                for cid, (pos, hero, sheet) in members.items()
            ]
        if name == "inventory":
            return [
                {"game_id": g, "item_id": i, "count": n}
                for g, bag in d.inventory.items()
                for i, n in bag.items()
            ]
        nested = {
            "entities": d.entities,
            "facts": d.facts,
            "memory_docs": d.docs,
            "turns": d.turns,
            "story_blocks": d.story,
            "notes": d.notes,
        }
        return [
            m.model_dump(mode="json") | {"game_id": g}
            for g, rows in nested[name].items()
            for m in rows.values()
        ]

    def _kept(self, table: BrowseTable, game_id: UUID | None, text: str) -> list[dict[str, Any]]:
        found = self._dicts(table.name)
        if game_id is not None and table.scope is not None:
            found = [r for r in found if str(r.get(table.scope)) == str(game_id)]
        if wanted := text.strip().casefold():
            found = [
                r
                for r in found
                if any(wanted in cell(r.get(c)).full.casefold() for c in table.columns)
            ]
        return found

    async def rows(
        self,
        table: BrowseTable,
        game_id: UUID | None,
        limit: int,
        offset: int,
        *,
        text: str = "",
        oldest: bool = False,
    ) -> BrowsePage:
        found = self._kept(table, game_id, text)
        found.sort(key=lambda r: tuple(_newest(r.get(c)) for c in table.order), reverse=not oldest)
        window = found[offset : offset + limit + 1]
        rows = [[cell(r.get(c)) for c in table.columns] for r in window[:limit]]
        return BrowsePage(table.columns, rows, more=len(window) > limit)

    async def count(self, table: BrowseTable, game_id: UUID | None, *, text: str = "") -> int:
        return len(self._kept(table, game_id, text))


class MemorySettings:
    def __init__(self, d: MemoryData) -> None:
        self.d = d

    async def all(self) -> dict[str, Any]:
        return json.loads(json.dumps(self.d.settings))  # a JSON round trip, like JSONB

    async def put(self, key: str, value: Any, at: datetime, by: UUID | None) -> None:
        self.d.settings[key] = json.loads(json.dumps(value))

    async def delete(self, key: str) -> None:
        self.d.settings.pop(key, None)


class InMemoryUnitOfWork:
    """Postgres-like: reads see committed data as of the start (or of the last lock taken
    before any write); commit merges only this unit's changes; locks are re-entrant and
    released at commit or exit."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store
        self._held: dict[str, asyncio.Lock] = {}

    async def __aenter__(self) -> Self:
        self._begin()
        return self

    def _begin(self) -> None:
        self._base = self._store.data.clone()
        self._data = self._base.clone()
        self.users = MemoryUsers(self._data)
        self.packs = MemoryPacks(self._data)
        self.games = MemoryGames(self._data)
        self.content = MemoryContent(self._data)
        self.party = MemoryParty(self._data)
        self.inventory = MemoryInventory(self._data)
        self.tokens = MemoryTokens(self._data)
        self.invites = MemoryInvites(self._data)
        self.usage = MemoryUsage(self._data)
        self.story = MemoryStory(self._data)
        self.entities = MemoryEntities(self._data)
        self.turns = MemoryTurns(self._data)
        self.memory = MemoryMemory(self._data)
        self.jobs = MemoryJobs(self._data)
        self.pictures = MemoryPictures(self._data)
        self.notes = MemoryNotes(self._data)
        self.audit = MemoryAudit(self._data)
        self.browse = MemoryBrowse(self._data)
        self.settings = MemorySettings(self._data)

    async def _lock(self, key: str) -> None:
        if key in self._held:
            return
        lock = self._store.locks.setdefault(key, asyncio.Lock())
        await lock.acquire()
        self._held[key] = lock
        if self._data != self._base:
            raise RuntimeError("take locks before writing in a unit of work")
        self._begin()  # see what the previous holder committed

    async def lock_game(self, game_id: UUID) -> None:
        await self._lock(f"game:{game_id}")

    async def lock_user(self, user_id: UUID) -> None:
        await self._lock(f"user:{user_id}")

    async def lock_pack(self, pack_id: str) -> None:
        await self._lock(f"pack:{pack_id}")

    def _release(self) -> None:
        for lock in self._held.values():
            lock.release()
        self._held.clear()

    async def commit(self) -> None:
        merge(self._store.data, self._base, self._data)
        self._release()
        self._begin()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._release()


def memory_uow_factory(store: MemoryStore | None = None) -> UnitOfWorkFactory:
    shared = store or MemoryStore()
    return lambda: InMemoryUnitOfWork(shared)


class PlainHasher:
    """A password 'hasher' for tests: readable and instant, but it yields to the event loop
    like the real one (which runs in a thread), so concurrency shows up in tests."""

    async def hash(self, password: str) -> str:
        await asyncio.sleep(0)
        return f"plain:{password}"

    async def verify(self, stored: str, password: str) -> bool:
        await asyncio.sleep(0)
        return stored == f"plain:{password}"


class FakeEmbedder:
    """Deterministic unit vectors from the words: equal texts are equal, texts sharing words
    are closer. Never downloads anything."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    @staticmethod
    def vector(text: str) -> list[float]:
        import math
        import re
        import zlib

        from taleweaver_server.domain.memory import EMBED_DIM

        v = [0.0] * EMBED_DIM
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            v[zlib.crc32(word.encode()) % EMBED_DIM] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        if not any(v):
            v[0], norm = 1.0, 1.0
        return [x / norm for x in v]

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self.vector(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        self.calls.append([text])
        return self.vector(text)

    async def warm(self) -> None:
        return None


class FakeImageGenerator:
    """Pictures without a GPU: the bytes name the request, so tests can tell them apart.
    Set `fail` to an exception to make every call raise it."""

    checkpoint = "fake-xl"

    def __init__(self) -> None:
        self.made: list[tuple[PictureRequest, bytes]] = []
        self.fail: Exception | None = None
        self.up = True

    async def generate(self, request: PictureRequest) -> bytes:
        if self.fail is not None:
            raise self.fail
        data = tiny_webp(f"{request.prompt}|{request.seed}")
        self.made.append((request, data))
        return data

    async def ping(self) -> bool:
        return self.up


def tiny_webp(seed: str) -> bytes:
    """A real 8x8 WebP whose colour comes from `seed` (browsers can draw it)."""
    import hashlib
    import io

    from PIL import Image

    r, g, b = hashlib.sha256(seed.encode()).digest()[:3]
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (r, g, b)).save(out, "WEBP", quality=85)
    return out.getvalue()
