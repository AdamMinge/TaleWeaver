"""One behaviour, two implementations: every test runs on the in-memory fakes and Postgres."""

import asyncio
from typing import Any
from uuid import uuid4

import pytest
from builders import at, game, state, user, version
from repo_helpers import setup_game, sheet
from taleweaver_engine.content import Item, Skill, Status
from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.models import (
    AuthToken,
    GameClock,
    GameOptions,
    GameStatus,
    Invite,
    RollFrequency,
    UserRole,
)
from taleweaver_server.domain.pictures import Picture
from taleweaver_server.domain.ports import UnitOfWorkFactory


async def test_user_round_trip_and_case_insensitive_lookup(uow_factory: UnitOfWorkFactory) -> None:
    u = user("Mira")
    async with uow_factory() as uow:
        await uow.users.add(u)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.users.get(u.id) == u
        assert await uow.users.by_username("mIRA") == u
        assert await uow.users.by_username("nobody") is None


async def test_duplicate_username_is_a_domain_error(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        await uow.users.add(user("Mira"))
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(DomainError, match="username already taken"):
            await uow.users.add(user("mira"))


async def test_uncommitted_changes_are_rolled_back(uow_factory: UnitOfWorkFactory) -> None:
    u = user()
    async with uow_factory() as uow:
        await uow.users.add(u)
    async with uow_factory() as uow:
        assert await uow.users.get(u.id) is None


async def test_exceptions_roll_back(uow_factory: UnitOfWorkFactory) -> None:
    u = user()
    with pytest.raises(RuntimeError):
        async with uow_factory() as uow:
            await uow.users.add(u)
            raise RuntimeError("boom")
    async with uow_factory() as uow:
        assert await uow.users.get(u.id) is None


async def test_pack_versions_revisions_checksums_and_latest_published(
    uow_factory: UnitOfWorkFactory,
) -> None:
    v1 = version(revision=1, checksum="a")
    v2 = version(revision=2, checksum="b")
    v3 = version(revision=3, checksum="c", published=False)
    async with uow_factory() as uow:
        assert await uow.packs.next_revision("p") == 1
        for v in (v1, v2, v3):
            await uow.packs.add_version(v)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.packs.next_revision("p") == 4
        assert await uow.packs.latest_published("p") == v2
        assert await uow.packs.get_version(v3.id) == v3
        assert await uow.packs.latest_published("nope") is None


async def test_list_packs_summaries(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        await uow.packs.add_version(version("witcher", 1, "w1", builtin=True))
        await uow.packs.add_version(version("lowlands", 1, "l1"))
        await uow.packs.add_version(version("lowlands", 2, "l2", name="The Lowlands"))
        await uow.commit()
    async with uow_factory() as uow:
        summaries = await uow.packs.list_packs()
    assert [(s.pack_id, s.name, s.builtin, s.latest_revision) for s in summaries] == [
        ("lowlands", "The Lowlands", False, 2),
        ("witcher", "Witcher", True, 1),
    ]


async def test_game_and_state_round_trip(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    changed = state(
        g.id,
        clock=GameClock(day=3, hour=21),
        location_id="wendt",
        turn=7,
        coins=12,
        pending_fight={"enemies": ["wolf"]},
        haggles={"haske": {"day": 2, "pct": -10}},
    )
    async with uow_factory() as uow:
        await uow.games.save_state(changed)
        await uow.games.touch(g.id, at(99))
        await uow.commit()
    async with uow_factory() as uow:
        loaded = await uow.games.get(g.id)
        assert loaded == g.model_copy(update={"last_played_at": at(99)})
        assert await uow.games.get_state(g.id) == changed


async def test_game_options_survive(uow_factory: UnitOfWorkFactory) -> None:
    owner, v = user(), version()
    g = game(owner.id, v).model_copy(
        update={
            "options": GameOptions(
                narration_language="Polish", rolls=RollFrequency.FEW, permadeath=True
            )
        }
    )
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(g, state(g.id))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.games.get(g.id) == g


async def test_list_for_owner_newest_first(uow_factory: UnitOfWorkFactory) -> None:
    owner, v = user(), version()
    older, newer = game(owner.id, v, minutes=1), game(owner.id, v, minutes=5)
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.packs.add_version(v)
        await uow.games.add(older, state(older.id))
        await uow.games.add(newer, state(newer.id))
        await uow.commit()
    async with uow_factory() as uow:
        assert [x.id for x in await uow.games.list_for_owner(owner.id)] == [newer.id, older.id]
        assert await uow.games.list_for_owner(user().id) == []


async def test_get_state_unknown_game_raises_not_found(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFoundError):
            await uow.games.get_state(user().id)
        assert await uow.games.get(user().id) is None


async def test_content_snapshot_round_trips_every_entry_and_generated_replaces(
    uow_factory: UnitOfWorkFactory,
) -> None:
    _, g = await setup_game(uow_factory)
    entries = [
        Skill(id="melee", attribute="might"),
        Status(
            id="bleed", stacking="intensity", effects=[{"damage": {"source": "slash", "power": 2}}]
        ),
        Item(
            id="potion",
            slot="consumable",
            value=10,
            use={"target": "self", "effects": [{"heal": {"power": 5}}]},
        ),
    ]
    charm = Item(id="gen:charm", slot="accessory", modifiers={"wits": 1})
    async with uow_factory() as uow:
        await uow.content.add_snapshot(g.id, entries)
        await uow.content.add_generated(g.id, charm)
        await uow.content.add_generated(g.id, charm.model_copy(update={"name": "Lucky Charm"}))
        await uow.commit()
    async with uow_factory() as uow:
        registry = await uow.content.registry(g.id)
    assert sorted(e.id for e in registry.entries()) == ["bleed", "gen:charm", "melee", "potion"]
    assert registry.get(Item, "gen:charm").name == "Lucky Charm"
    assert registry.get(Status, "bleed") == entries[1]


async def test_party_order_hero_and_save(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.party.add(g.id, sheet("mira_companion"), position=1, is_hero=False)
        await uow.party.add(g.id, sheet("hero"), position=0, is_hero=True)
        await uow.commit()
    async with uow_factory() as uow:
        assert [s.id for s in await uow.party.members(g.id)] == ["hero", "mira_companion"]
        assert (await uow.party.hero(g.id)).id == "hero"
        await uow.party.save(g.id, sheet("hero", hp=3))
        await uow.commit()
    async with uow_factory() as uow:
        assert (await uow.party.hero(g.id)).hp == 3
        with pytest.raises(NotFoundError):
            await uow.party.save(g.id, sheet("ghost"))


async def test_inventory_change_removes_at_zero_and_refuses_negative(
    uow_factory: UnitOfWorkFactory,
) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        assert await uow.inventory.change(g.id, "potion", 2) == 2
        assert await uow.inventory.change(g.id, "rope", 1) == 1
        assert await uow.inventory.change(g.id, "potion", -2) == 0
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.inventory.counts(g.id) == {"rope": 1}
        with pytest.raises(DomainError, match="not enough rope"):
            await uow.inventory.change(g.id, "rope", -2)


async def test_overlapping_units_of_work_keep_each_others_writes(
    uow_factory: UnitOfWorkFactory,
) -> None:
    a, b = user("ana"), user("bo")
    async with uow_factory() as first, uow_factory() as second:
        await first.users.add(a)
        await second.users.add(b)
        await first.commit()
        await second.commit()
    async with uow_factory() as uow:
        assert await uow.users.get(a.id) == a
        assert await uow.users.get(b.id) == b


async def test_game_lock_serializes_read_modify_write(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)

    async def add_one() -> None:
        async with uow_factory() as uow:
            await uow.lock_game(g.id)
            await uow.inventory.change(g.id, "x", 1)
            await asyncio.sleep(0.05)
            await uow.commit()

    await asyncio.gather(add_one(), add_one())
    async with uow_factory() as uow:
        assert await uow.inventory.counts(g.id) == {"x": 2}


async def test_locks_are_reentrant_and_released_at_commit(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as first:
        await first.lock_game(g.id)
        await first.lock_game(g.id)  # again: no deadlock
        await first.commit()
        async with uow_factory() as second:
            await asyncio.wait_for(second.lock_game(g.id), 2)


async def test_second_lock_waits_for_the_first_commit(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    locked, release, acquired = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def first() -> None:
        async with uow_factory() as uow:
            await uow.lock_game(g.id)
            locked.set()
            await release.wait()
            await uow.commit()

    async def second() -> None:
        await locked.wait()
        async with uow_factory() as uow:
            await uow.lock_game(g.id)
            acquired.set()

    tasks = [asyncio.create_task(first()), asyncio.create_task(second())]
    await locked.wait()
    await asyncio.sleep(0.2)
    assert not acquired.is_set()
    release.set()
    await asyncio.wait_for(acquired.wait(), 5)
    await asyncio.gather(*tasks)


async def test_different_games_and_packs_do_not_block(uow_factory: UnitOfWorkFactory) -> None:
    _, a = await setup_game(uow_factory, 1)
    _, b = await setup_game(uow_factory, 2)
    async with uow_factory() as first, uow_factory() as second:
        await first.lock_game(a.id)
        await first.lock_pack("p")
        await asyncio.wait_for(second.lock_game(b.id), 2)
        await asyncio.wait_for(second.lock_pack("q"), 2)


async def test_tokens_round_trip_touch_and_delete(uow_factory: UnitOfWorkFactory) -> None:
    owner = user()
    token = AuthToken(
        id=uuid4(), user_id=owner.id, token_hash="h1", created_at=at(0), last_used_at=at(0)
    )
    async with uow_factory() as uow:
        await uow.users.add(owner)
        await uow.tokens.add(token)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.tokens.by_hash("h1") == token
        assert await uow.tokens.by_hash("nope") is None
        await uow.tokens.touch(token.id, at(5))
        await uow.commit()
    async with uow_factory() as uow:
        touched = await uow.tokens.by_hash("h1")
        assert touched is not None and touched.last_used_at == at(5)
        await uow.tokens.delete(token.id)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.tokens.by_hash("h1") is None


async def test_deleting_a_users_tokens(uow_factory: UnitOfWorkFactory) -> None:
    a, b = user("ana"), user("bo")
    async with uow_factory() as uow:
        await uow.users.add(a)
        await uow.users.add(b)
        for owner, h in ((a, "a1"), (a, "a2"), (b, "b1")):
            await uow.tokens.add(
                AuthToken(
                    id=uuid4(), user_id=owner.id, token_hash=h, created_at=at(0), last_used_at=at(0)
                )
            )
        await uow.commit()
    async with uow_factory() as uow:
        await uow.tokens.delete_for_user(a.id)
        await uow.commit()
    async with uow_factory() as uow:
        assert [await uow.tokens.by_hash(h) is None for h in ("a1", "a2", "b1")] == [
            True,
            True,
            False,
        ]


async def test_invites_round_trip_and_single_use(uow_factory: UnitOfWorkFactory) -> None:
    admin, newcomer = user("root", role=UserRole.ADMIN), user("newbie")
    invite = Invite(
        id=uuid4(),
        code_hash="c1",
        role=UserRole.PLAYER,
        created_by=admin.id,
        created_at=at(0),
        expires_at=at(60),
    )
    async with uow_factory() as uow:
        await uow.users.add(admin)
        await uow.users.add(newcomer)
        await uow.invites.add(invite)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.invites.by_hash("c1") == invite
        await uow.invites.mark_used(invite.id, newcomer.id, at(3))
        await uow.commit()
    async with uow_factory() as uow:
        used = await uow.invites.by_hash("c1")
        assert used is not None and (used.used_by, used.used_at) == (newcomer.id, at(3))
        with pytest.raises(DomainError, match="invite already used"):
            await uow.invites.mark_used(invite.id, admin.id, at(4))


async def test_game_status_change(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.games.set_status(g.id, GameStatus.ARCHIVED)
        await uow.commit()
    async with uow_factory() as uow:
        loaded = await uow.games.get(g.id)
    assert loaded is not None and loaded.status == GameStatus.ARCHIVED


async def test_usage_spent_since_and_per_game(uow_factory: UnitOfWorkFactory) -> None:
    from datetime import timedelta
    from decimal import Decimal

    from taleweaver_server.domain.llm import LLMUsage
    from taleweaver_server.domain.models import UsageRecord

    owner, g = await setup_game(uow_factory)
    other = user("other")

    def rec(who, cost, minutes, game_id=None):  # type: ignore[no-untyped-def]
        return UsageRecord(
            id=uuid4(),
            user_id=who,
            game_id=game_id,
            role="narrate",
            provider="anthropic",
            model="claude-opus-5-5",
            usage=LLMUsage(10, 5, 1, 2),
            cost_usd=Decimal(cost),
            created_at=at(minutes),
        )

    async with uow_factory() as uow:
        await uow.users.add(other)
        await uow.usage.add(rec(owner.id, "0.100000", 0, g.id))
        await uow.usage.add(rec(owner.id, "0.250000", 30, g.id))
        await uow.usage.add(rec(owner.id, "1.000000", 60))
        await uow.usage.add(rec(other.id, "5.000000", 60))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.usage.spent(owner.id, at(0)) == Decimal("1.350000")
        assert await uow.usage.spent(owner.id, at(30)) == Decimal("1.250000")
        assert await uow.usage.spent(owner.id, at(0) + timedelta(days=1)) == Decimal("0")
        assert await uow.usage.for_game(g.id) == Decimal("0.350000")


async def test_story_append_numbers_per_game_and_after(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.models import NewBlock

    _, a = await setup_game(uow_factory, 1)
    _, b = await setup_game(uow_factory, 2)
    async with uow_factory() as uow:
        assert await uow.story.last_seq(a.id) == 0
        first = await uow.story.append(
            a.id,
            0,
            [NewBlock(kind="player", text="look"), NewBlock(kind="system", text="hi")],
            at(1),
        )
        await uow.story.append(b.id, 0, [NewBlock(kind="narration", text="elsewhere")], at(1))
        await uow.commit()
    async with uow_factory() as uow:
        more = await uow.story.append(
            a.id, 1, [NewBlock(kind="dialogue", text="Fools.", speaker="Haske")], at(2)
        )
        await uow.commit()
    assert [x.seq for x in first] == [1, 2] and more[0].seq == 3
    async with uow_factory() as uow:
        assert await uow.story.last_seq(a.id) == 3
        assert [x.text for x in await uow.story.after(a.id, 0)] == ["look", "hi", "Fools."]
        assert [x.seq for x in await uow.story.after(a.id, 1)] == [2, 3]
        assert [x.seq for x in await uow.story.after(a.id, 0, limit=2)] == [2, 3]
        assert (await uow.story.after(a.id, 2))[0].speaker == "Haske"
        assert [x.text for x in await uow.story.after(b.id, 0)] == ["elsewhere"]
        assert await uow.story.after(a.id, 99) == []


def entity(game_id, id: str, kind: str, **update: object):  # type: ignore[no-untyped-def]
    from taleweaver_server.domain.world import Entity

    return Entity(
        game_id=game_id,
        id=id,
        kind=kind,
        name=id.title(),
        summary=f"about {id}",
        created_turn=0,
        updated_turn=0,
    ).model_copy(update=update)


async def test_entities_put_get_list_and_replace(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_engine.economy.haggle import Attitude
    from taleweaver_server.domain.world import EntityKind

    _, g = await setup_game(uow_factory)
    haske = entity(
        g.id, "haske", "person", attitude=Attitude.FRIENDLY, place_id="wendt", sheet=sheet("haske")
    )
    async with uow_factory() as uow:
        await uow.entities.put(entity(g.id, "wendt", "place"))
        await uow.entities.put(entity(g.id, "lost-wagons", "quest", secret=True, created_turn=1))
        await uow.entities.put(haske)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.entities.get(g.id, "haske") == haske
        assert await uow.entities.get(g.id, "nobody") is None
        people = await uow.entities.list(g.id, kinds={EntityKind.PERSON})
        assert [e.id for e in people] == ["haske"]
        assert [e.id for e in await uow.entities.list(g.id)] == ["haske", "wendt", "lost-wagons"]
        await uow.entities.put(haske.model_copy(update={"summary": "a ferryman"}))
        await uow.commit()
    async with uow_factory() as uow:
        again = await uow.entities.get(g.id, "haske")
        assert again is not None and again.summary == "a ferryman"
        assert again.sheet == sheet("haske") and again.attitude == Attitude.FRIENDLY
        quest = await uow.entities.get(g.id, "lost-wagons")
        assert quest is not None and quest.secret
        assert again.shop is None


async def test_entity_shop_round_trips(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    oda = entity(g.id, "oda", "person", place_id="wendt").model_copy(
        update={"shop": {"sword": 1, "potion": 3, "antidote": 0}}
    )
    async with uow_factory() as uow:
        await uow.entities.put(oda)
        await uow.commit()
    async with uow_factory() as uow:
        stored = await uow.entities.get(g.id, "oda")
    assert stored is not None and stored.shop == {"sword": 1, "potion": 3, "antidote": 0}


async def test_quest_steps_and_a_persons_faction_round_trip(
    uow_factory: UnitOfWorkFactory,
) -> None:
    from taleweaver_server.domain.world import QuestStep

    _, g = await setup_game(uow_factory)
    steps = (QuestStep(text="Find the ferryman", done=True), QuestStep(text="Cross the marsh"))
    quest = entity(g.id, "wagons", "quest").model_copy(update={"steps": steps})
    member = entity(g.id, "oda", "person").model_copy(update={"faction_id": "guild"})
    async with uow_factory() as uow:
        await uow.entities.put(quest)
        await uow.entities.put(member)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.entities.get(g.id, "wagons") == quest
        assert await uow.entities.get(g.id, "oda") == member
        await uow.entities.put(member.model_copy(update={"faction_id": None}))
        await uow.commit()
    async with uow_factory() as uow:
        left = await uow.entities.get(g.id, "oda")
    assert left is not None and left.faction_id is None


async def test_entities_list_filters_by_status(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.world import EntityStatus

    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.entities.put(entity(g.id, "a", "quest"))
        await uow.entities.put(entity(g.id, "b", "quest", status=EntityStatus.RESOLVED))
        await uow.commit()
    async with uow_factory() as uow:
        active = await uow.entities.list(g.id, status=EntityStatus.ACTIVE)
        assert [e.id for e in active] == ["a"]


async def test_entities_are_per_game(uow_factory: UnitOfWorkFactory) -> None:
    _, a = await setup_game(uow_factory, 1)
    _, b = await setup_game(uow_factory, 2)
    async with uow_factory() as uow:
        await uow.entities.put(entity(a.id, "wendt", "place"))
        await uow.entities.put(entity(b.id, "wendt", "place", name="Other Wendt"))
        await uow.commit()
    async with uow_factory() as uow:
        first, second = await uow.entities.get(a.id, "wendt"), await uow.entities.get(b.id, "wendt")
        assert first is not None and second is not None
        assert (first.name, second.name) == ("Wendt", "Other Wendt")


async def test_turns_add_last_recent_and_set_narration(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.plan import Gate, GiveItem, OpResult, TurnPlan, TurnRecord

    _, g = await setup_game(uow_factory)
    plan = TurnPlan(
        interpretation="look",
        operations=[
            GiveItem(
                op="give_item",
                item="potion",
                count=1,
                when=Gate(check="talk", outcomes=["success"]),
            )
        ],
        narration_notes="",
        follow_up=False,
    )
    result = OpResult(round=1, index=0, op="give_item", status="skipped", summary="no potion")

    def turn(n: int) -> TurnRecord:
        return TurnRecord(
            game_id=g.id,
            number=n,
            kind="opening" if n == 0 else "action",
            player_input="" if n == 0 else f"act {n}",
            plans=(plan,),
            results=(result,),
            narration=f"told {n}",
            created_at=at(n),
        )

    async with uow_factory() as uow:
        assert await uow.turns.last(g.id) is None
        for n in range(3):
            await uow.turns.add(turn(n))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.turns.last(g.id) == turn(2)
        assert [t.number for t in await uow.turns.recent(g.id, 2)] == [1, 2]
        await uow.turns.set_narration(g.id, 1, "again")
        await uow.commit()
    async with uow_factory() as uow:
        assert [t.narration for t in await uow.turns.recent(g.id, 3)] == [
            "told 0",
            "again",
            "told 2",
        ]


async def test_party_remove_companion_not_hero(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.party.add(g.id, sheet("hero"), position=0, is_hero=True)
        await uow.party.add(g.id, sheet("haske"), position=1, is_hero=False)
        await uow.commit()
    async with uow_factory() as uow:
        await uow.party.remove(g.id, "haske")
        with pytest.raises(DomainError):
            await uow.party.remove(g.id, "hero")
        await uow.commit()
    async with uow_factory() as uow:
        assert [s.id for s in await uow.party.members(g.id)] == ["hero"]


# --- memory ---------------------------------------------------------------------------


def fact(game_id, text: str, subject: str | None = None, **update: object):  # type: ignore[no-untyped-def]
    from taleweaver_server.domain.memory import Fact

    return Fact(
        id=uuid4(), game_id=game_id, subject_id=subject, text=text, secret=False, created_turn=1
    ).model_copy(update=update)


def summary(game_id, text: str, turn: int, **update: object):  # type: ignore[no-untyped-def]
    from taleweaver_server.domain.memory import MemoryDoc

    return MemoryDoc(
        id=uuid4(),
        game_id=game_id,
        kind="summary",
        fact_id=None,
        text=text,
        secret=False,
        turn_from=turn,
        turn_to=turn,
        created_at=at(turn),
    ).model_copy(update=update)


async def test_facts_add_list_by_subject_and_supersede(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory, 1)
    _, other = await setup_game(uow_factory, 2)
    owes = fact(g.id, "Haske owes the guild money", "haske")
    async with uow_factory() as uow:
        await uow.memory.add_fact(owes)
        await uow.memory.add_fact(fact(g.id, "Wendt floods every spring", "wendt"))
        await uow.commit()
    paid = fact(g.id, "Haske paid the guild", "haske", created_turn=4)
    async with uow_factory() as uow:
        assert [f.text for f in await uow.memory.facts(g.id, subjects={"haske"})] == [owes.text]
        assert await uow.memory.supersede(g.id, owes.id, paid) is True
        assert await uow.memory.supersede(g.id, owes.id, None) is False  # already superseded
        assert await uow.memory.supersede(other.id, paid.id, None) is False  # not that game
        await uow.commit()
    async with uow_factory() as uow:
        assert [f.text for f in await uow.memory.facts(g.id, subjects={"haske"})] == [paid.text]
        assert len(await uow.memory.facts(g.id)) == 2
        hits = await uow.memory.search(g.id, "haske guild", None, limit=5, secrets=True)
        assert [h.text for h in hits] == [paid.text]  # the superseded fact left the index


async def test_summaries_newest_last(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        for turn in (1, 2, 3):
            await uow.memory.add_summary(summary(g.id, f"scene {turn}", turn))
        await uow.commit()
    async with uow_factory() as uow:
        assert [d.text for d in await uow.memory.summaries(g.id, 2)] == ["scene 2", "scene 3"]


async def test_search_full_text_secrets_and_games(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory, 1)
    _, other = await setup_game(uow_factory, 2)
    async with uow_factory() as uow:
        await uow.memory.add_fact(fact(g.id, "Haske owes the guild money", "haske"))
        await uow.memory.add_fact(fact(g.id, "The marsh road floods at night"))
        await uow.memory.add_fact(fact(g.id, "Haske sank the wagons", "haske", secret=True))
        await uow.memory.add_fact(fact(other.id, "Haske is a stranger here"))
        await uow.commit()
    async with uow_factory() as uow:
        shown = await uow.memory.search(g.id, "who is haske?", None, limit=5, secrets=False)
        assert [h.text for h in shown] == ["Haske owes the guild money"]
        everything = await uow.memory.search(g.id, "who is haske?", None, limit=5, secrets=True)
        assert {h.text for h in everything} == {
            "Haske owes the guild money",
            "Haske sank the wagons",
        }
        assert await uow.memory.search(g.id, "?? a", None, limit=5, secrets=True) == []


async def test_search_fuses_vectors_when_present(uow_factory: UnitOfWorkFactory) -> None:
    from fakes import FakeEmbedder

    _, g = await setup_game(uow_factory)
    docs = [summary(g.id, "rain on the river", 1), summary(g.id, "a debt to the guild", 2)]
    async with uow_factory() as uow:
        for d in docs:
            await uow.memory.add_summary(d)
            await uow.memory.set_embedding(d.id, FakeEmbedder.vector(d.text))
        await uow.commit()
    async with uow_factory() as uow:
        query = FakeEmbedder.vector("a debt to the guild")
        hits = await uow.memory.search(g.id, "zzzz", query, limit=5, secrets=False)
        assert hits[0].text == "a debt to the guild"


async def test_unembedded_and_set_embedding(uow_factory: UnitOfWorkFactory) -> None:
    from fakes import FakeEmbedder

    _, g = await setup_game(uow_factory)
    a, b = summary(g.id, "one", 1), summary(g.id, "two", 2)
    async with uow_factory() as uow:
        await uow.memory.add_summary(a)
        await uow.memory.add_summary(b)
        await uow.commit()
    async with uow_factory() as uow:
        assert {d.id for d in await uow.memory.unembedded(10)} == {a.id, b.id}
        await uow.memory.set_embedding(a.id, FakeEmbedder.vector("one"))
        await uow.commit()
    async with uow_factory() as uow:
        assert [d.id for d in await uow.memory.unembedded(10)] == [b.id]


async def test_state_round_trips_memory_fields(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        before = await uow.games.get_state(g.id)
        assert (before.memory_next, before.recap_turn) == (1, -1)
        await uow.games.save_state(
            before.model_copy(
                update={
                    "memory_next": 6,
                    "memory_failures": 2,
                    "recap": "Previously…",
                    "recap_turn": 5,
                    "recap_shown_turn": 4,
                }
            )
        )
        await uow.commit()
    async with uow_factory() as uow:
        after = await uow.games.get_state(g.id)
    assert (after.memory_next, after.memory_failures, after.recap) == (6, 2, "Previously…")
    assert (after.recap_turn, after.recap_shown_turn) == (5, 4)


# --- jobs -----------------------------------------------------------------------------


async def test_jobs_enqueue_dedupes_claims_and_reschedules(uow_factory: UnitOfWorkFactory) -> None:
    from datetime import timedelta

    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.jobs.enqueue("memory_pass", g.id, "pass", {}, at(10))
        await uow.jobs.enqueue("memory_pass", g.id, "pass", {}, at(5))  # already pending
        await uow.jobs.enqueue("recap", g.id, "recap", {}, at(20))
        await uow.jobs.enqueue("recap", g.id, "recap", {}, at(30), reschedule=True)
        await uow.commit()
    stale = timedelta(minutes=10)
    async with uow_factory() as uow:
        assert await uow.jobs.claim(at(9), at(9) - stale) is None  # nothing due yet
        job = await uow.jobs.claim(at(10), at(10) - stale)
        await uow.commit()
    assert job is not None and (job.kind, job.status, job.attempts) == ("memory_pass", "running", 1)
    async with uow_factory() as uow:
        assert await uow.jobs.claim(at(11), at(11) - stale) is None  # running, fresh; recap at 30
        again = await uow.jobs.claim(at(25), at(25) - stale)  # running for 15 minutes: stale
        await uow.commit()
    assert again is not None and again.id == job.id and again.attempts == 2
    async with uow_factory() as uow:
        await uow.jobs.finish(job.id, at(26))
        await uow.jobs.enqueue("memory_pass", g.id, "pass", {}, at(27))  # a new one now
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.jobs.claim(at(29), at(29) - stale) is not None  # the new pass (27)
        assert await uow.jobs.claim(at(29), at(29) - stale) is None  # recap moved to 30
        recap = await uow.jobs.claim(at(30), at(30) - stale)
        await uow.commit()
    assert recap is not None and recap.kind == "recap"


async def test_a_job_enqueued_turn_after_turn_keeps_its_one_row(
    uow_factory: UnitOfWorkFactory,
) -> None:
    """Every turn queues the same memory pass and moves the same recap on one pooled
    connection. Postgres plans a prepared statement generically after five runs; the
    conflict target's partial-index condition must still match then (it once came out
    as bound parameters and failed the sixth turn)."""
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        for minute in range(10):
            await uow.jobs.enqueue("memory_pass", g.id, "pass", {}, at(minute))
            await uow.jobs.enqueue("recap", g.id, "recap", {}, at(minute + 20), reschedule=True)
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.jobs.claim(at(100), at(0))
        second = await uow.jobs.claim(at(100), at(0))
        assert await uow.jobs.claim(at(100), at(0)) is None  # one row each
        await uow.commit()
    assert first is not None and second is not None
    assert {first.kind, second.kind} == {"memory_pass", "recap"}


async def test_jobs_retry_refund_and_give_up(uow_factory: UnitOfWorkFactory) -> None:
    from datetime import timedelta

    _, g = await setup_game(uow_factory)
    stale = timedelta(minutes=10)
    async with uow_factory() as uow:
        await uow.jobs.enqueue("embed", None, "embed", {"n": 1}, at(0))
        await uow.commit()
    async with uow_factory() as uow:
        job = await uow.jobs.claim(at(0), at(0) - stale)
        assert job is not None and job.game_id is None and job.payload == {"n": 1}
        await uow.jobs.retry(job.id, at(5), "Postpone", at(0), refund=True)
        await uow.commit()
    async with uow_factory() as uow:
        job = await uow.jobs.claim(at(5), at(5) - stale)
        assert job is not None and job.attempts == 1  # the postponed claim was refunded
        await uow.jobs.give_up(job.id, "x" * 500, at(6))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.jobs.claim(at(60), at(60) - stale) is None
        failed = await uow.jobs.get(job.id)
    assert failed is not None and failed.status == "failed" and len(failed.last_error or "") == 200
    assert g is not None


async def test_claim_skips_locked_rows(uow_factory: UnitOfWorkFactory) -> None:
    from datetime import timedelta

    from fakes import InMemoryUnitOfWork

    async with uow_factory() as probe:
        if isinstance(probe, InMemoryUnitOfWork):
            pytest.skip("row locks are Postgres's: FOR UPDATE SKIP LOCKED")
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.jobs.enqueue("memory_pass", g.id, "pass", {}, at(0))
        await uow.jobs.enqueue("recap", g.id, "recap", {}, at(1))
        await uow.commit()
    stale = timedelta(minutes=10)
    async with uow_factory() as first, uow_factory() as second:
        mine = await first.jobs.claim(at(5), at(5) - stale)  # not committed: row still locked
        theirs = await second.jobs.claim(at(5), at(5) - stale)
        assert mine is not None and theirs is not None and mine.id != theirs.id


async def test_story_tone_survives(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.models import NewBlock

    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.story.append(g.id, 1, [NewBlock(kind="roll", text="r", tone="bad")], at(1))
        await uow.commit()
    async with uow_factory() as uow:
        (block,) = await uow.story.after(g.id, 0)
    assert block.tone == "bad"


async def test_story_keeps_a_speakers_portrait_and_a_rolls_dice(
    uow_factory: UnitOfWorkFactory,
) -> None:
    from taleweaver_protocol import RollSide, RollView
    from taleweaver_server.domain.models import NewBlock

    roll = RollView(
        sides=[
            RollSide(name="Mira", natural=14, dropped=3, bonuses=[("Presence", 2)], total=16),
        ],
        dc=12,
        outcome="success",
        reason="a wary ferryman",
    )
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.story.append(
            g.id,
            1,
            [
                NewBlock(kind="roll", text="r", tone="good", roll=roll),
                NewBlock(kind="dialogue", text="Hm.", speaker="Haske", speaker_ref="entity/haske"),
            ],
            at(1),
        )
        await uow.commit()
    async with uow_factory() as uow:
        rolled, said = await uow.story.after(g.id, 0)
    assert rolled.roll == roll and rolled.speaker_ref is None
    assert said.speaker_ref == "entity/haske" and said.roll is None


async def test_notes_number_list_delete(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory, 1)
    _, other = await setup_game(uow_factory, 2)
    async with uow_factory() as uow:
        await uow.lock_game(g.id)
        first = await uow.notes.add(g.id, "Haske owes money", at(1))
        second = await uow.notes.add(g.id, "ask about the ferry", at(2))
        await uow.notes.add(other.id, "elsewhere", at(2))
        await uow.commit()
    assert (first.number, second.number) == (1, 2)
    async with uow_factory() as uow:
        assert await uow.notes.delete(g.id, 1) is True
        assert await uow.notes.delete(g.id, 1) is False
        await uow.commit()
    async with uow_factory() as uow:
        assert [(n.number, n.text) for n in await uow.notes.list(g.id)] == [
            (2, "ask about the ferry")
        ]
        assert [n.text for n in await uow.notes.list(other.id)] == ["elsewhere"]
        third = await uow.notes.add(g.id, "third", at(3))
    assert third.number == 3  # #2 keeps its number


async def test_story_search_matches_all_words_in_one_game(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.models import NewBlock

    _, g = await setup_game(uow_factory, 1)
    _, other = await setup_game(uow_factory, 2)
    async with uow_factory() as uow:
        await uow.story.append(
            g.id,
            1,
            [
                NewBlock(kind="narration", text="The Ferry creaks in the rain."),
                NewBlock(kind="narration", text="The ferry is gone."),
                NewBlock(kind="narration", text="Rain again."),
            ],
            at(1),
        )
        await uow.story.append(other.id, 1, [NewBlock(kind="narration", text="ferry rain")], at(1))
        await uow.commit()
    async with uow_factory() as uow:
        found = await uow.story.search(g.id, ["ferry", "rain"], limit=5)
        assert [b.text for b in found] == ["The Ferry creaks in the rain."]
        newest = await uow.story.search(g.id, ["ferry"], limit=5)
        assert [b.text for b in newest] == ["The ferry is gone.", "The Ferry creaks in the rain."]


async def test_deleting_an_impossible_note_number_is_just_false(
    uow_factory: UnitOfWorkFactory,
) -> None:
    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        assert await uow.notes.delete(g.id, 99_999_999_999) is False


# --- the admin's views ---------------------------------------------------------------


async def test_audit_add_and_recent_newest_first(uow_factory: UnitOfWorkFactory) -> None:
    from datetime import timedelta
    from uuid import uuid4

    from builders import T0
    from taleweaver_server.domain.models import AuditEntry

    admin = user("root", role=UserRole.ADMIN)
    entries = [
        AuditEntry(
            id=uuid4(),
            at=T0 + timedelta(minutes=i),
            admin_id=admin.id,
            action="invite",
            target=f"t{i}",
            detail={"role": "player"},
        )
        for i in range(3)
    ]
    async with uow_factory() as uow:
        await uow.users.add(admin)
        for e in entries:
            await uow.audit.add(e)
        await uow.commit()
    async with uow_factory() as uow:
        assert [e.target for e in await uow.audit.recent(2, 0)] == ["t2", "t1"]
        assert await uow.audit.recent(2, 2) == [entries[0]]


async def test_users_list(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        await uow.users.add(user("bob"))
        await uow.users.add(user("alice"))
        await uow.commit()
    async with uow_factory() as uow:
        assert [u.username for u in await uow.users.list()] == ["alice", "bob"]


async def test_single_field_updates_keep_the_rest(uow_factory: UnitOfWorkFactory) -> None:
    from decimal import Decimal

    alice = user("alice", password_hash="h1", daily_limit_usd=Decimal("3"))
    async with uow_factory() as uow:
        await uow.users.add(alice)
        await uow.commit()
    async with uow_factory() as uow:
        await uow.users.set_disabled(alice.id, True)
        await uow.commit()
    async with uow_factory() as uow:
        await uow.users.set_password_hash(alice.id, "h2")
        await uow.commit()
    async with uow_factory() as uow:
        await uow.users.set_limits(alice.id, None, Decimal("9.50"))
        await uow.commit()
    async with uow_factory() as uow:
        got = await uow.users.get(alice.id)
    assert got is not None
    assert (got.disabled, got.password_hash) == (True, "h2")
    assert (got.daily_limit_usd, got.monthly_limit_usd) == (None, Decimal("9.50"))
    assert (got.username, got.created_at) == (alice.username, alice.created_at)


async def test_spent_all_sums_every_user(uow_factory: UnitOfWorkFactory) -> None:
    from datetime import timedelta
    from decimal import Decimal
    from uuid import uuid4

    from builders import T0
    from taleweaver_server.domain.llm import LLMUsage
    from taleweaver_server.domain.models import UsageRecord

    a, b = user("ann"), user("ben")

    def spend(who: Any, cost: str, minutes: int) -> UsageRecord:
        return UsageRecord(
            id=uuid4(),
            user_id=who.id,
            game_id=None,
            role="decide",
            provider="x",
            model="m",
            usage=LLMUsage(input_tokens=1, output_tokens=1),
            cost_usd=Decimal(cost),
            created_at=T0 + timedelta(minutes=minutes),
        )

    async with uow_factory() as uow:
        await uow.users.add(a)
        await uow.users.add(b)
        for record in (spend(a, "0.10", 0), spend(b, "0.25", 5), spend(a, "1.00", -60)):
            await uow.usage.add(record)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.usage.spent_all(T0) == Decimal("0.35")
        assert await uow.usage.spent_all(T0 + timedelta(days=1)) == Decimal("0")


async def test_recent_games_across_owners_skip_archived(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.models import GameStatus

    _, old = await setup_game(uow_factory, minutes=0)
    _, new = await setup_game(uow_factory, minutes=5)
    async with uow_factory() as uow:
        assert [g.id for g in await uow.games.recent(10)] == [new.id, old.id]
        await uow.games.set_status(old.id, GameStatus.ARCHIVED)
        await uow.commit()
    async with uow_factory() as uow:
        assert [g.id for g in await uow.games.recent(10)] == [new.id]
        assert len(await uow.games.recent(0)) == 0


async def test_job_counts(uow_factory: UnitOfWorkFactory) -> None:
    from datetime import timedelta

    from builders import T0

    async with uow_factory() as uow:
        for key in ("a", "b", "c"):
            await uow.jobs.enqueue("embed", None, key, {}, T0)
        await uow.commit()
    async with uow_factory() as uow:
        running = await uow.jobs.claim(T0 + timedelta(seconds=1), T0 - timedelta(hours=1))
        assert running is not None
        await uow.commit()
    async with uow_factory() as uow:
        failed = await uow.jobs.claim(T0 + timedelta(seconds=2), T0 - timedelta(hours=1))
        assert failed is not None
        await uow.jobs.give_up(failed.id, "boom", T0 + timedelta(seconds=3))
        await uow.commit()
    async with uow_factory() as uow:
        counts = await uow.jobs.counts(T0 + timedelta(seconds=42))
    assert (counts.queued, counts.running, counts.failed) == (1, 1, 1)
    assert counts.oldest_queued_seconds == 42


# --- the games inspector's reads and the delete ---------------------------------------


def _turn(game_id: Any, n: int) -> Any:
    from taleweaver_server.domain.plan import TurnRecord

    return TurnRecord(
        game_id=game_id,
        number=n,
        kind="action",
        player_input=f"act {n}",
        plans=(),
        results=(),
        narration=f"told {n}",
        created_at=at(n),
    )


async def test_games_search_filters_by_status_owner_and_title(
    uow_factory: UnitOfWorkFactory,
) -> None:
    from taleweaver_server.domain.models import GameStatus

    _, a = await setup_game(uow_factory, minutes=0)
    owner_b, b = await setup_game(uow_factory, minutes=5)
    async with uow_factory() as uow:
        await uow.games.set_status(a.id, GameStatus.ENDED)
        await uow.commit()
    async with uow_factory() as uow:
        assert [g.id for g in await uow.games.search(None, None, "", 10, 0)] == [b.id, a.id]
        assert [g.id for g in await uow.games.search(GameStatus.ENDED, None, "", 10, 0)] == [a.id]
        assert [g.id for g in await uow.games.search(None, owner_b.id, "", 10, 0)] == [b.id]
        assert [g.id for g in await uow.games.search(None, None, "drowned", 10, 0)] == [b.id, a.id]
        assert await uow.games.search(None, None, "nothing like it", 10, 0) == []
        assert [g.id for g in await uow.games.search(None, None, "", 1, 1)] == [a.id]
        assert await uow.games.search(None, None, "%", 10, 0) == []  # no LIKE wildcards


async def test_delete_game_cascades_and_keeps_usage(uow_factory: UnitOfWorkFactory) -> None:
    from decimal import Decimal

    from taleweaver_server.domain.llm import LLMUsage
    from taleweaver_server.domain.models import NewBlock, UsageRecord

    owner, g = await setup_game(uow_factory)
    record = UsageRecord(
        id=uuid4(),
        user_id=owner.id,
        game_id=g.id,
        role="decide",
        provider="x",
        model="m",
        usage=LLMUsage(input_tokens=1, output_tokens=1),
        cost_usd=Decimal("0.10"),
        created_at=at(1),
    )
    async with uow_factory() as uow:
        await uow.usage.add(record)
        await uow.turns.add(_turn(g.id, 1))
        await uow.story.append(g.id, 1, [NewBlock(kind="narration", text="x")], at(1))
        await uow.jobs.enqueue("recap", g.id, "recap", {}, at(1))
        await uow.commit()
    async with uow_factory() as uow:
        await uow.games.delete(g.id)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.games.get(g.id) is None
        assert await uow.turns.last(g.id) is None and await uow.story.after(g.id, 0) == []
        assert await uow.usage.spent(owner.id, at(0)) == Decimal("0.10")  # spend history stays
        assert (await uow.jobs.counts(at(2))).queued == 0
        with pytest.raises(NotFoundError):
            await uow.games.get_state(g.id)


async def test_turns_and_story_pages_newest_first(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.models import NewBlock

    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        for n in range(1, 6):
            await uow.turns.add(_turn(g.id, n))
            await uow.story.append(g.id, n, [NewBlock(kind="narration", text=f"b{n}")], at(n))
        await uow.commit()
    async with uow_factory() as uow:
        assert [t.number for t in await uow.turns.page(g.id, 2, 0)] == [5, 4]
        assert [t.number for t in await uow.turns.page(g.id, 2, 4)] == [1]
        assert [b.text for b in await uow.story.page(g.id, 2, 1)] == ["b4", "b3"]


async def test_all_docs(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.memory import Fact, MemoryDoc

    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        await uow.memory.add_fact(
            Fact(
                id=uuid4(),
                game_id=g.id,
                subject_id=None,
                text="a secret",
                secret=True,
                created_turn=1,
            )
        )
        await uow.memory.add_summary(
            MemoryDoc(
                id=uuid4(),
                game_id=g.id,
                kind="summary",
                fact_id=None,
                text="they met",
                secret=False,
                turn_from=1,
                turn_to=2,
                created_at=at(2),
            )
        )
        await uow.commit()
    async with uow_factory() as uow:
        docs = await uow.memory.all_docs(g.id)
    assert sorted(d.text for d in docs) == ["a secret", "they met"]


# --- the data browser ------------------------------------------------------------------


def test_browse_lists_the_allow_list() -> None:
    from taleweaver_server.domain.browse import ALLOWED

    assert [t.name for t in ALLOWED] == [
        "users",
        "games",
        "game_state",
        "party_members",
        "inventory",
        "entities",
        "facts",
        "memory_docs",
        "turns",
        "story_blocks",
        "notes",
        "usage",
        "jobs",
        "invites",
        "audit_log",
    ]
    by_name = {t.name: t for t in ALLOWED}
    assert "password_hash" not in by_name["users"].columns
    assert "code_hash" not in by_name["invites"].columns
    assert (
        "embedding" not in by_name["memory_docs"].columns
        and "tsv" not in by_name["memory_docs"].columns
    )
    assert "auth_tokens" not in by_name


async def test_browse_rows_page_and_scope_by_game(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.browse import table_named
    from taleweaver_server.domain.models import NewBlock

    _, a = await setup_game(uow_factory, minutes=0)
    _, b = await setup_game(uow_factory, minutes=5)
    async with uow_factory() as uow:
        await uow.story.append(
            a.id, 0, [NewBlock(kind="narration", text=f"a{i}") for i in range(3)], at(1)
        )
        await uow.story.append(b.id, 0, [NewBlock(kind="narration", text="b0")], at(2))
        await uow.commit()
    story = table_named("story_blocks")
    assert story is not None
    async with uow_factory() as uow:
        scoped = await uow.browse.rows(story, a.id, 2, 0)
        rest = await uow.browse.rows(story, a.id, 2, 2)
        everyone = await uow.browse.rows(story, None, 10, 0)
        games = await uow.browse.rows(table_named("games"), b.id, 10, 0)  # type: ignore[arg-type]
    text = scoped.columns.index("text")
    assert [r[text].text for r in scoped.rows] == ["a2", "a1"] and scoped.more
    assert [r[text].text for r in rest.rows] == ["a0"] and not rest.more
    assert len(everyone.rows) == 4
    assert [r[games.columns.index("id")].text for r in games.rows] == [str(b.id)]


async def test_browse_counts_searches_and_reads_oldest_first(
    uow_factory: UnitOfWorkFactory,
) -> None:
    from taleweaver_server.domain.browse import table_named
    from taleweaver_server.domain.models import NewBlock

    _, a = await setup_game(uow_factory, minutes=0)
    _, b = await setup_game(uow_factory, minutes=5)
    async with uow_factory() as uow:
        words = ["Rain on the FERRY", "a 100% chance_of rain", "Dry roads"]
        await uow.story.append(a.id, 0, [NewBlock(kind="narration", text=t) for t in words], at(1))
        await uow.story.append(b.id, 0, [NewBlock(kind="narration", text="ferry b")], at(2))
        await uow.commit()
    story = table_named("story_blocks")
    assert story is not None
    text = story.columns.index("text")
    async with uow_factory() as uow:
        assert await uow.browse.count(story, None) == 4
        assert await uow.browse.count(story, a.id) == 3
        assert await uow.browse.count(story, a.id, text="ferry") == 1
        assert await uow.browse.count(story, None, text="  Ferry ") == 2
        literal = await uow.browse.rows(story, None, 10, 0, text="100%")  # no wildcards
        assert [r[text].text for r in literal.rows] == ["a 100% chance_of rain"]
        assert await uow.browse.count(story, None, text="e_of") == 1
        assert await uow.browse.count(story, None, text="nowhere") == 0
        oldest = await uow.browse.rows(story, a.id, 2, 0, oldest=True)
        assert [r[text].text for r in oldest.rows] == words[:2] and oldest.more


async def test_browse_never_shows_secret_columns(uow_factory: UnitOfWorkFactory) -> None:
    from taleweaver_server.domain.browse import table_named

    async with uow_factory() as uow:
        await uow.users.add(user("mira", password_hash="plain:secret words"))
        await uow.commit()
    async with uow_factory() as uow:
        page = await uow.browse.rows(table_named("users"), None, 10, 0)  # type: ignore[arg-type]
    assert page.rows and all(
        not c.text.startswith("plain:") and not c.full.startswith("plain:")
        for row in page.rows
        for c in row
    )
    assert "password_hash" not in page.columns


def test_cells_know_their_kind_and_are_cut() -> None:
    from datetime import UTC, datetime
    from decimal import Decimal
    from uuid import UUID

    from taleweaver_server.domain.browse import Cell, cell
    from taleweaver_server.domain.world import EntityKind

    some = UUID("12345678-1234-5678-1234-567812345678")
    assert cell(None) == Cell("empty", "", "")
    assert cell(3) == Cell("number", "3", "3") and cell(Decimal("0.25")).kind == "number"
    assert cell(True) == Cell("bool", "yes", "yes") and cell(False).text == "no"
    assert cell({"a": [1, 2]}) == Cell("json", '{"a":[1,2]}', '{\n  "a": [\n    1,\n    2\n  ]\n}')
    noon = cell(datetime(2026, 12, 8, 12, 5, tzinfo=UTC))
    assert (noon.kind, noon.text, noon.full) == (
        "time",
        "2026-12-08 12:05",
        "2026-12-08T12:05:00+00:00",
    )
    assert cell(some) == Cell("id", str(some), str(some)) and cell(str(some)).kind == "id"
    assert cell(EntityKind.PLACE) == Cell("text", "place", "place")
    stored = cell("2026-11-26T12:00:00Z")  # a time kept as text reads as a time
    assert (stored.kind, stored.text) == ("time", "2026-11-26 12:00")
    assert cell("2026-11-26 the day").kind == "text" and cell("2026-13-45T99:99").kind == "text"
    assert cell("") == Cell("empty", "", "") and cell("  ").kind == "empty"
    long = cell("x" * 400)
    assert len(long.text) == 300 and long.text.endswith("\u2026") and long.full == "x" * 400
    assert len(cell("y" * 30_000).full) == 20_000


async def test_browse_pages_through_ties_without_losing_rows(
    uow_factory: UnitOfWorkFactory,
) -> None:
    """Paging over a column with ties (Postgres orders ties freely) sees every row once."""
    from taleweaver_server.domain.browse import table_named
    from taleweaver_server.domain.world import Entity, EntityKind

    _, g = await setup_game(uow_factory)
    async with uow_factory() as uow:
        for i in range(260):
            await uow.entities.put(
                Entity(
                    game_id=g.id,
                    id=f"e{i:03}",
                    kind=EntityKind.PERSON,
                    name=f"E{i}",
                    summary="-",
                    created_turn=0,
                    updated_turn=i % 3,
                )
            )
        await uow.commit()
    table = table_named("entities")
    assert table is not None
    seen: list[str] = []
    async with uow_factory() as uow:
        for page in range(6):
            got = await uow.browse.rows(table, g.id, 50, page * 50)
            seen += [r[table.columns.index("id")].text for r in got.rows]
    assert len(seen) == 260 and len(set(seen)) == 260


# --- pack drafts ---------------------------------------------------------------------


async def test_versions_list_drafts_and_published(uow_factory: UnitOfWorkFactory) -> None:
    live = version("p", 1, "c1")
    draft = version("p", 2, "c2", published=False)
    other = version("q", 1, "c3")
    async with uow_factory() as uow:
        for v in (live, draft, other):
            await uow.packs.add_version(v)
        await uow.commit()
    async with uow_factory() as uow:
        assert [v.revision for v in await uow.packs.versions("p")] == [2, 1]
        assert {v.pack_id for v in await uow.packs.versions(None)} == {"p", "q"}


async def test_set_published_and_delete_draft_only(uow_factory: UnitOfWorkFactory) -> None:
    live = version("p", 1, "c1")
    draft = version("p", 2, "c2", published=False)
    async with uow_factory() as uow:
        await uow.packs.add_version(live)
        await uow.packs.add_version(draft)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.packs.delete_draft(live.id) is False
        await uow.packs.set_published(draft.id, "Renamed", "a new description")
        await uow.commit()
    async with uow_factory() as uow:
        got = await uow.packs.latest_published("p")
        assert got is not None and got.id == draft.id and got.name == "Renamed"
        assert await uow.packs.delete_draft(draft.id) is False  # published now
    third = version("p", 3, "c4", published=False)
    async with uow_factory() as uow:
        await uow.packs.add_version(third)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.packs.delete_draft(third.id) is True
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.packs.get_version(third.id) is None


async def test_latest_published_and_the_catalog_ignore_drafts(
    uow_factory: UnitOfWorkFactory,
) -> None:
    live = version("p", 1, "c1")
    draft = version("p", 2, "c2", published=False).model_copy(update={"name": "Draft name"})
    only_draft = version("q", 1, "c3", published=False)
    async with uow_factory() as uow:
        await uow.packs.add_version(live)
        await uow.packs.add_version(draft)
        await uow.packs.add_version(only_draft)
        await uow.commit()
    async with uow_factory() as uow:
        latest = await uow.packs.latest_published("p")
        summaries = await uow.packs.list_packs()
    assert latest is not None and latest.revision == 1
    assert [(s.pack_id, s.latest_revision, s.name) for s in summaries] == [("p", 1, live.name)]


async def test_settings_put_all_delete(uow_factory: UnitOfWorkFactory) -> None:
    from builders import T0

    admin = user("root", role=UserRole.ADMIN)
    async with uow_factory() as uow:
        await uow.users.add(admin)
        await uow.settings.put("memory", {"window": 12, "idle_minutes": 30}, T0, admin.id)
        await uow.settings.put("default_pack", "base", T0, None)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.settings.all() == {
            "memory": {"window": 12, "idle_minutes": 30},
            "default_pack": "base",
        }
        await uow.settings.put("default_pack", "sea", T0, admin.id)  # replaces
        await uow.settings.delete("memory")
        await uow.settings.delete("never-set")  # no error
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.settings.all() == {"default_pack": "sea"}


async def test_set_options_round_trips(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    options = g.options.model_copy(
        update={"main_model": "claude-sonnet-5-5", "cheap_model": "claude-opus-5"}
    )
    async with uow_factory() as uow:
        await uow.games.set_options(g.id, options)
        await uow.commit()
    async with uow_factory() as uow:
        loaded = await uow.games.get(g.id)
    assert loaded is not None and loaded.options == options
    assert loaded.model_copy(update={"options": g.options}) == g  # nothing else changed


def _picture(key: str, **update: object) -> Picture:
    from taleweaver_server.domain.pictures import PictureKey

    k = PictureKey.parse(key)
    base = Picture(
        key=key,
        pack_id=k.pack_id,
        game_id=k.game_id,
        kind=k.kind,
        subject_id=k.subject,
        prompt="a halberd, grim oil",
        negative="text",
        style_hash="0123456789abcdef",
        seed=7,
        remakes=0,
        checkpoint="sdxl",
        width=1024,
        height=1024,
        created_at=at(0),
    )
    return base.model_copy(update=update)


async def test_picture_round_trip_and_replace(uow_factory: UnitOfWorkFactory) -> None:
    p = _picture("pack/moor/item/halberd")
    async with uow_factory() as uow:
        assert await uow.pictures.get(p.key) is None
        await uow.pictures.put(p, b"one")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.pictures.get(p.key) == (p, b"one")
        assert await uow.pictures.info(p.key) == p
        newer = p.model_copy(update={"remakes": 1, "seed": 8})
        await uow.pictures.put(newer, b"two")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.pictures.get(p.key) == (newer, b"two")


async def test_pictures_listed_by_pack_and_kind(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        for key in ("pack/moor/item/b", "pack/moor/item/a", "pack/moor/creature/wolf"):
            await uow.pictures.put(_picture(key), b"x")
        await uow.pictures.put(_picture("pack/fen/item/a"), b"x")
        await uow.commit()
    async with uow_factory() as uow:
        items = await uow.pictures.for_pack("moor", "item")
        assert [p.key for p in items] == ["pack/moor/item/a", "pack/moor/item/b"]
        assert len(await uow.pictures.for_pack("moor", None)) == 3


async def test_game_pictures_go_with_the_game(uow_factory: UnitOfWorkFactory) -> None:
    _, g = await setup_game(uow_factory)
    mine = _picture(f"game/{g.id}/entity/old-mill")
    async with uow_factory() as uow:
        await uow.pictures.put(mine, b"mill")
        await uow.pictures.put(_picture("pack/moor/item/a"), b"x")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.pictures.for_game(g.id) == [mine]
        await uow.games.delete(g.id)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.pictures.get(mine.key) is None
        assert await uow.pictures.info("pack/moor/item/a") is not None


async def test_picture_needs_exactly_one_owner(uow_factory: UnitOfWorkFactory) -> None:
    both = _picture("pack/moor/item/a", game_id=uuid4())
    async with uow_factory() as uow:
        with pytest.raises(ValueError, match="one owner"):
            await uow.pictures.put(both, b"x")


async def test_claim_takes_lower_priority_first(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        await uow.jobs.enqueue("picture", None, "pack/m/item/a", {}, at(0), priority=10)
        await uow.jobs.enqueue("picture", None, "pack/m/item/b", {}, at(5))
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.jobs.claim(at(10), at(-60))
        second = await uow.jobs.claim(at(10), at(-60))
        await uow.commit()
    assert first is not None and first.key == "pack/m/item/b" and first.priority == 0
    assert second is not None and second.key == "pack/m/item/a" and second.priority == 10


async def test_asking_again_at_a_lower_priority_lifts_a_queued_job(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        await uow.jobs.enqueue("picture", None, "pack/m/item/a", {}, at(0), priority=10)
        await uow.jobs.enqueue("picture", None, "pack/m/item/b", {}, at(0), priority=10)
        await uow.commit()
    async with uow_factory() as uow:  # a player asks for b now
        await uow.jobs.enqueue("picture", None, "pack/m/item/b", {}, at(1))
        await uow.jobs.enqueue("picture", None, "pack/m/item/a", {}, at(1), priority=20)
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.jobs.claim(at(2), at(-60))
        second = await uow.jobs.claim(at(2), at(-60))
        await uow.commit()
    assert first is not None and (first.key, first.priority) == ("pack/m/item/b", 0)
    assert second is not None and (second.key, second.priority) == ("pack/m/item/a", 10)


async def test_claim_can_be_limited_to_kinds(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        await uow.jobs.enqueue("picture", None, "pack/m/item/a", {}, at(0))
        await uow.jobs.enqueue("embed", None, "docs", {}, at(1))
        await uow.commit()
    async with uow_factory() as uow:
        got = await uow.jobs.claim(at(10), at(-60), kinds={"embed", "recap"})
        none = await uow.jobs.claim(at(10), at(-60), kinds={"recap"})
        await uow.commit()
    assert got is not None and got.kind == "embed"
    assert none is None


async def test_cancel_queued_removes_only_matching_queued_batch_jobs(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        await uow.jobs.enqueue("picture", None, "pack/moor/item/a", {}, at(0), priority=10)
        await uow.jobs.enqueue("picture", None, "pack/moor/item/b", {}, at(1), priority=10)
        await uow.jobs.enqueue("picture", None, "pack/moor/item/c", {}, at(0))  # a player's
        await uow.jobs.enqueue("picture", None, "pack/fen/item/a", {}, at(2), priority=10)
        await uow.commit()
    async with uow_factory() as uow:
        running = await uow.jobs.claim(at(3), at(-60), kinds={"picture"})  # moor/c (priority 0)
        running2 = await uow.jobs.claim(at(3), at(-60), kinds={"picture"})  # moor/a
        await uow.commit()
    assert running is not None and running2 is not None
    async with uow_factory() as uow:
        removed = await uow.jobs.cancel_queued("picture", "pack/moor/", 10)
        await uow.commit()
    assert removed == 1  # the other moor batch job is running: it finishes
    async with uow_factory() as uow:
        left = await uow.jobs.claim(at(3), at(-60), kinds={"picture"})
        await uow.commit()
    assert left is not None and left.key == "pack/fen/item/a"


async def test_unfinished_lists_queued_and_running_keys_by_prefix(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        for key in ("pack/moor/item/a", "pack/moor/item/b", "pack/moor/item/c", "pack/fen/item/a"):
            await uow.jobs.enqueue("picture", None, key, {}, at(0))
        await uow.jobs.enqueue("embed", None, "pack/moor/item/z", {}, at(5))
        await uow.commit()
    async with uow_factory() as uow:
        running = await uow.jobs.claim(at(1), at(-60), kinds={"picture"})
        done = await uow.jobs.claim(at(1), at(-60), kinds={"picture"})
        assert running is not None and done is not None
        await uow.jobs.finish(done.id, at(1))
        await uow.commit()
    async with uow_factory() as uow:
        keys = await uow.jobs.unfinished("picture", "pack/moor/")
    finished = {done.key}
    assert keys == sorted({"pack/moor/item/a", "pack/moor/item/b", "pack/moor/item/c"} - finished)


async def test_failed_lists_given_up_jobs_by_key_prefix(uow_factory: UnitOfWorkFactory) -> None:
    async with uow_factory() as uow:
        for key in ("pack/moor/item/a", "pack/moor/item/b", "pack/fen/item/a"):
            await uow.jobs.enqueue("picture", None, key, {}, at(0))
        await uow.commit()
    async with uow_factory() as uow:
        for _ in range(3):
            job = await uow.jobs.claim(at(1), at(-60))
            assert job is not None
            await uow.jobs.give_up(job.id, "ImageFailedError", at(1))
        await uow.commit()
    async with uow_factory() as uow:  # moor/a is asked for again and made
        await uow.jobs.enqueue("picture", None, "pack/moor/item/a", {}, at(2))
        await uow.commit()
    async with uow_factory() as uow:
        again = await uow.jobs.claim(at(3), at(-60))
        assert again is not None
        await uow.jobs.finish(again.id, at(3))
        await uow.commit()
    async with uow_factory() as uow:
        failed = await uow.jobs.failed("picture", "pack/moor/")
    assert [j.key for j in failed] == ["pack/moor/item/b"]
