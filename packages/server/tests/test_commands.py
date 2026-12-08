"""The play commands, through the registry, over in-memory storage."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest
from api_helpers import MemoryApp, memory_app
from fakes import memory_uow_factory
from taleweaver_engine.character import from_archetype
from taleweaver_engine.content import Archetype
from taleweaver_engine.economy.haggle import Attitude
from taleweaver_protocol import ErrorMessage, Panel, ServerMessage
from taleweaver_server.application.commands import (
    CommandContext,
    CommandRegistry,
    default_commands,
)
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.memory import Fact
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus, QuestStep


@dataclass
class Table:
    m: MemoryApp
    game_id: Any
    player: User

    async def run(self, line: str, user: User | None = None) -> list[ServerMessage]:
        name, *args = line.lstrip("/").split()
        return await self.m.services.commands.run(self.game_id, user or self.player, name, args)

    async def panel(self, line: str) -> Panel:
        (reply,) = await self.run(line)
        assert isinstance(reply, Panel), reply
        return reply

    async def error(self, line: str, user: User | None = None) -> ErrorMessage:
        (reply,) = await self.run(line, user)
        assert isinstance(reply, ErrorMessage), reply
        return reply


async def table(*companions: tuple[str, str]) -> Table:
    m = memory_app()
    player = await m.add_user()
    await m.publish_base_pack()
    game_id = await m.services.create_game.execute(
        NewGame(
            owner_id=player.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
        )
    )
    async with memory_uow_factory(m.store)() as uow:
        registry = await uow.content.registry(game_id)
        for position, (id, name) in enumerate(companions, 1):
            sheet = from_archetype(registry.get(Archetype, "scout"), id, name)
            await uow.party.add(game_id, sheet, position=position, is_hero=False)
        await uow.commit()
    return Table(m, game_id, player)


def rows(panel: Panel) -> dict[str, str]:
    return dict(panel.rows)


async def test_sheet_stats_skills_abilities_gear_for_hero_and_companion() -> None:
    t = await table(("haske", "Old Haske"))
    sheet = rows(await t.panel("/sheet"))
    assert sheet["Level"] == "1" and sheet["XP"] == "0 / 100"
    assert sheet["HP"] == "44/44" and sheet["MP"] == "11/11"
    assert "Defense" in sheet and sheet["Attribute points"] == "0"
    stats = await t.panel("/stats")
    assert stats.panel == "stats" and rows(stats)["Might"] == "4"
    assert rows(await t.panel("/skills"))["Melee"] == "2 · might"
    assert rows(await t.panel("/abilities")) == {"—": "no abilities yet"}
    gear = rows(await t.panel("/worn"))
    assert gear["Main hand"] == "Sword" and gear["Off hand"] == "—"
    haske = await t.panel("/stats ha")
    assert haske.title.startswith("Old Haske") and rows(haske)["Agility"] == "4"


async def test_unknown_member_and_ambiguous_prefix_are_command_errors() -> None:
    t = await table(("haske", "Old Haske"), ("hal", "Hal"))
    nobody = await t.error("/sheet nobody")
    assert (
        nobody.code == "bad_command" and nobody.message == "No one in the party is called nobody."
    )
    both = await t.error("/sheet ha")
    assert both.message.startswith("Which one?") and "Hal" in both.message
    long = await t.error("/sheet " + "x" * 300)
    assert len(long.message) < 100


async def test_case_doesnt_matter() -> None:
    t = await table()
    assert (await t.panel("/INVENTORY")).panel == "inventory"
    assert (await t.panel("/Party")).panel == "party"


async def test_commands_have_one_name() -> None:
    t = await table()
    assert (await t.panel("/inventory")).panel == "inventory"
    assert (await t.error("/inv")).message == "unknown command: /inv — /help lists them"


@dataclass(frozen=True)
class Secret:
    name: str = "secretdoor"
    aliases: tuple[str, ...] = ()
    usage: str = "/secretdoor"
    help: str = "for admins"
    admin_only: bool = True

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        return [Panel(panel="debug", title="Behind the door", rows=[])]


def with_secret_door(t: Table) -> CommandRegistry:
    s = t.m.services
    return CommandRegistry(
        [*default_commands(s.cost_report), Secret()],
        s.load_world,
        memory_uow_factory(t.m.store),
        s.clock,
    )


async def test_unknown_and_admin_only_look_the_same_to_players() -> None:
    t = await table()
    registry = with_secret_door(t)
    hidden = await registry.run(t.game_id, t.player, "secretdoor", [])
    nope = await registry.run(t.game_id, t.player, "nope", [])
    assert isinstance(hidden[0], ErrorMessage) and isinstance(nope[0], ErrorMessage)
    assert hidden[0].code == nope[0].code == "unknown_command"
    assert hidden[0].message.replace("secretdoor", "X") == nope[0].message.replace("nope", "X")
    admin = t.player.model_copy(update={"role": UserRole.ADMIN})
    (opened,) = await registry.run(t.game_id, admin, "secretdoor", [])
    assert isinstance(opened, Panel) and opened.title == "Behind the door"


async def test_help_lists_what_this_user_may_run() -> None:
    t = await table()
    registry = with_secret_door(t)
    (player_help,) = await registry.run(t.game_id, t.player, "help", [])
    admin = t.player.model_copy(update={"role": UserRole.ADMIN})
    (admin_help,) = await registry.run(t.game_id, admin, "help", [])
    assert isinstance(player_help, Panel) and isinstance(admin_help, Panel)
    usages = [u for u, _ in player_help.rows]
    assert "/sheet [who]" in usages and "/secretdoor" not in usages
    assert "/retry" in usages  # the GM's own command is listed too
    assert "/secretdoor" in [u for u, _ in admin_help.rows]


@pytest.mark.parametrize("line", ["/cost"])
async def test_cost_still_answers(line: str) -> None:
    t = await table()
    assert rows(await t.panel(line))["Today"].startswith("$0.00")


# --- knowledge ----------------------------------------------------------------------


SECRETS = ("cave", "Smuggler", "sank the wagons", "Hidden Hoard")


async def world_table() -> Table:
    t = await table()

    def entity(id: str, kind: EntityKind, name: str, **more: Any) -> Entity:
        return Entity(
            game_id=t.game_id,
            id=id,
            kind=kind,
            name=name,
            summary=f"about {name}",
            created_turn=0,
            updated_turn=0,
            **more,
        )

    async with memory_uow_factory(t.m.store)() as uow:
        for e in [
            entity("wendt", EntityKind.PLACE, "Wendt"),
            entity("cave", EntityKind.PLACE, "The Cave", secret=True),
            entity(
                "haske",
                EntityKind.PERSON,
                "Old Haske",
                attitude=Attitude.FRIENDLY,
                place_id="wendt",
            ),
            entity("smuggler", EntityKind.PERSON, "The Smuggler", secret=True, place_id="wendt"),
            entity("guild", EntityKind.FACTION, "The Guild"),
            entity("wagons", EntityKind.QUEST, "Find the Wagons"),
            entity("hoard", EntityKind.QUEST, "Hidden Hoard", secret=True),
            entity("ferry", EntityKind.THREAD, "The Ferry Toll", status=EntityStatus.RESOLVED),
        ]:
            await uow.entities.put(e)
        for subject, text, secret in [
            ("haske", "Haske owes the guild money", False),
            ("haske", "Haske sank the wagons", True),
        ]:
            await uow.memory.add_fact(
                Fact(
                    id=uuid4(),
                    game_id=t.game_id,
                    subject_id=subject,
                    text=text,
                    secret=secret,
                    created_turn=1,
                )
            )
        s = await uow.games.get_state(t.game_id)
        await uow.games.save_state(s.model_copy(update={"location_id": "wendt"}))
        await uow.commit()
    return t


def no_secrets(panel: Panel) -> None:
    text = f"{panel.title} {panel.rows}"
    for secret in SECRETS:
        assert secret not in text, (secret, panel)


async def test_journal_shows_known_quests_leads_and_done() -> None:
    t = await world_table()
    journal = await t.panel("/journal")
    no_secrets(journal)
    labels = [label for label, _ in journal.rows]
    assert "Find the Wagons" in labels and any("The Ferry Toll" in label for label in labels)


async def test_codex_lists_and_describes_without_secrets() -> None:
    t = await world_table()
    everything = await t.panel("/codex")
    no_secrets(everything)
    assert "Old Haske" in str(everything.rows) and "The Guild" in str(everything.rows)
    haske = await t.panel("/codex has")
    no_secrets(haske)
    assert "Haske owes the guild money" in str(haske.rows) and "friendly" in str(haske.rows)
    missing = await t.error("/codex smug")
    assert missing.message == "Nothing in the codex matches smug."


async def test_places_marks_here_and_lists_people() -> None:
    t = await world_table()
    places = await t.panel("/places")
    no_secrets(places)
    assert ("Wendt (here)", "about Wendt") in places.rows or any(
        "Wendt (here)" in label for label, _ in places.rows
    )
    assert "Old Haske" in str(places.rows)


async def test_look_finds_entity_member_or_item() -> None:
    t = await world_table()
    assert "Old Haske" in (await t.panel("/look haske")).title
    assert (await t.panel("/look mira")).panel == "sheet"
    potion = await t.panel("/look potion")
    assert "heal 10" in str(potion.rows) and "Price" in dict(potion.rows)
    assert (await t.error("/look")).message == "Look at what? Try /look <name>."
    assert (await t.error("/look dragon")).message == "You see no dragon here."
    assert (await t.error("/look smuggler")).message == "You see no smuggler here."


class BrokenEmbedder:
    async def embed(self, texts):  # type: ignore[no-untyped-def]
        raise RuntimeError("no model")

    async def embed_query(self, text):  # type: ignore[no-untyped-def]
        raise RuntimeError("no model")

    async def warm(self) -> None:
        return None


async def test_recall_is_player_safe() -> None:
    t = await world_table()
    recall = await t.panel("/recall haske wagons")
    no_secrets(recall)
    assert "Haske owes the guild money" in str(recall.rows)
    s = t.m.services
    broken = CommandRegistry(
        default_commands(s.cost_report),
        s.load_world,
        memory_uow_factory(t.m.store),
        s.clock,
        BrokenEmbedder(),
    )
    (answer,) = await broken.run(t.game_id, t.player, "recall", ["guild"])
    assert isinstance(answer, Panel) and "Haske owes the guild money" in str(answer.rows)
    nothing = await t.panel("/recall zzzz")
    assert nothing.rows == [("—", "Nothing comes to mind.")]


async def test_revealing_makes_it_show() -> None:
    t = await world_table()
    async with memory_uow_factory(t.m.store)() as uow:
        smuggler = await uow.entities.get(t.game_id, "smuggler")
        assert smuggler is not None
        await uow.entities.put(smuggler.model_copy(update={"secret": False}))
        await uow.commit()
    assert "The Smuggler" in str((await t.panel("/codex")).rows)


async def test_note_notes_unnote_and_errors() -> None:
    t = await table()
    noted = await t.panel("/note Haske owes money")
    assert noted.rows == [("Noted", "#1: Haske owes money")]
    await t.panel("/note ask about the ferry")
    assert (await t.panel("/notes")).rows == [
        ("#1", "Haske owes money"),
        ("#2", "ask about the ferry"),
    ]
    assert (await t.panel("/unnote 1")).rows == [("Removed", "#1")]
    assert (await t.panel("/notes")).rows == [("#2", "ask about the ferry")]
    assert (await t.error("/unnote 9")).message == "There's no note #9."
    assert (await t.error("/unnote x")).message == "There's no note #x."
    assert "Note what" in (await t.error("/note")).message
    assert "500" in (await t.error("/note " + "y" * 501)).message
    assert (await t.panel("/unnote 2")).rows == [("Removed", "#2")]
    assert (await t.panel("/notes")).rows == [("—", "no notes yet")]


async def test_find_groups_sources_caps_and_hides_secrets() -> None:
    from builders import at
    from taleweaver_server.domain.models import NewBlock

    t = await world_table()
    await t.panel("/note Haske owes the guild")
    async with memory_uow_factory(t.m.store)() as uow:
        await uow.story.append(
            t.game_id,
            1,
            [NewBlock(kind="narration", text=f"Haske waves, time {i}.") for i in range(8)]
            + [
                NewBlock(kind="narration", text="Haske sank the wagons, you think.")
            ],  # in the story: seen
            at(1),
        )
        await uow.commit()
    found = await t.panel("/find haske")
    sources = [label for label, _ in found.rows]
    assert sources[0] == "note" and "codex" in sources and "memory" in sources
    assert sources.count("story") == 5
    texts = str(found.rows)
    assert "Haske owes the guild money" in texts  # the memory fact
    assert "The Smuggler" not in texts
    assert not any(source == "memory" and "sank" in text for source, text in found.rows)
    nothing = await t.panel("/find zzzz")
    assert nothing.rows == [("—", "Nothing found for zzzz.")]
    assert "three letters" in (await t.error("/find a")).message


async def test_debug_for_admin_only() -> None:
    from decimal import Decimal

    from builders import at
    from taleweaver_server.domain.llm import LLMUsage
    from taleweaver_server.domain.models import UsageRecord
    from taleweaver_server.domain.plan import OpResult, TurnPlan, TurnRecord

    t = await world_table()
    async with memory_uow_factory(t.m.store)() as uow:
        await uow.turns.add(
            TurnRecord(
                game_id=t.game_id,
                number=1,
                kind="action",
                player_input="I wait",
                plans=(
                    TurnPlan.model_validate(
                        {
                            "interpretation": "waits",
                            "narration_notes": "",
                            "follow_up": False,
                            "operations": [
                                {
                                    "op": "pass_time",
                                    "hours": 2,
                                    "when": {"check": "", "outcomes": []},
                                }
                            ],
                        }
                    ),
                ),
                results=(
                    OpResult(
                        round=1, index=0, op="pass_time", status="applied", summary="2 hours pass"
                    ),
                ),
                narration="Time passes.",
                created_at=at(1),
            )
        )
        await uow.usage.add(
            UsageRecord(
                id=uuid4(),
                user_id=t.player.id,
                game_id=t.game_id,
                role="decide",
                provider="anthropic",
                model="claude-opus-5-5",
                usage=LLMUsage(100, 20, 50, 0),
                cost_usd=Decimal("0.001400"),
                created_at=at(1),
            )
        )
        await uow.commit()
    assert (await t.error("/debug")).code == "unknown_command"
    admin = t.player.model_copy(update={"role": UserRole.ADMIN})
    (panel,) = await t.run("/debug", admin)
    assert isinstance(panel, Panel) and panel.panel == "debug"
    labels = [label for label, _ in panel.rows]
    assert "op 1.0" in labels and "→ applied" in labels and "tokens decide" in labels
    assert "in 100 · out 20 · cached 50" in dict(panel.rows)["tokens decide"]


@dataclass(frozen=True)
class Exploding:
    name: str = "boom"
    aliases: tuple[str, ...] = ()
    usage: str = "/boom"
    help: str = "always fails"
    admin_only: bool = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        raise KeyError("an unexpected bug")


async def test_a_failing_command_is_an_error_message_not_a_dead_connection() -> None:
    t = await table()
    s = t.m.services
    registry = CommandRegistry(
        [*default_commands(s.cost_report), Exploding()],
        s.load_world,
        memory_uow_factory(t.m.store),
        s.clock,
    )
    (failed,) = await registry.run(t.game_id, t.player, "boom", [])
    assert isinstance(failed, ErrorMessage) and failed.code == "command_failed"
    assert "bug" not in failed.message
    await s.archive_game.execute(t.game_id, t.player.id)
    (gone,) = await registry.run(t.game_id, t.player, "party", [])
    assert isinstance(gone, ErrorMessage) and gone.code == "bad_command"


async def test_unnote_with_an_absurd_number() -> None:
    t = await table()
    assert (await t.error("/unnote 99999999999")).message == "There's no note #99999999999."


async def test_debug_shows_the_turns_own_usage() -> None:
    from decimal import Decimal

    from builders import at
    from taleweaver_server.domain.llm import LLMUsage
    from taleweaver_server.domain.models import UsageRecord
    from taleweaver_server.domain.plan import TurnRecord

    t = await table()

    def turn(n: int, minute: int) -> TurnRecord:
        return TurnRecord(
            game_id=t.game_id,
            number=n,
            kind="action",
            player_input=f"act {n}",
            plans=(),
            results=(),
            narration="",
            created_at=at(minute),
        )

    def spent(role: str, minute: int) -> UsageRecord:
        return UsageRecord(
            id=uuid4(),
            user_id=t.player.id,
            game_id=t.game_id,
            role=role,
            provider="anthropic",
            model="claude-opus-5-5",
            usage=LLMUsage(1, 1),
            cost_usd=Decimal("0.01"),
            created_at=at(minute),
        )

    async with memory_uow_factory(t.m.store)() as uow:
        await uow.turns.add(turn(1, 10))
        await uow.usage.add(spent("old", 5))  # before turn 1: not this turn
        await uow.usage.add(spent("decide", 18))  # turn 2's calls finish before it's recorded
        await uow.usage.add(spent("narrate", 19))
        await uow.turns.add(turn(2, 20))
        await uow.commit()
    admin = t.player.model_copy(update={"role": UserRole.ADMIN})
    (panel,) = await t.run("/debug", admin)
    assert isinstance(panel, Panel)
    roles = [label for label, _ in panel.rows if label.startswith("tokens")]
    assert roles == ["tokens decide", "tokens narrate"]


async def test_facts_and_summaries_naming_a_secret_stay_hidden() -> None:
    t = await world_table()
    async with memory_uow_factory(t.m.store)() as uow:
        await uow.memory.add_fact(
            Fact(
                id=uuid4(),
                game_id=t.game_id,
                subject_id="haske",
                text="Haske meets the Smuggler at night",
                secret=False,
                created_turn=2,
            )
        )
        haske = await uow.entities.get(t.game_id, "haske")
        assert haske is not None
        await uow.entities.put(haske.model_copy(update={"summary": "works for the smuggler"}))
        await uow.commit()
    for line in ("/codex haske", "/codex", "/places", "/recall haske", "/find haske"):
        shown = await t.panel(line)
        assert "Smuggler" not in str(shown.rows) and "smuggler" not in str(shown.rows), line


async def test_gear_is_a_screen_and_worn_the_panel() -> None:
    from taleweaver_protocol import ScreenState

    t = await table()
    (reply,) = await t.run("/gear")
    assert isinstance(reply, ScreenState) and reply.screen == "gear"
    worn = await t.panel("/worn")
    assert worn.panel == "gear"


async def test_party_lists_every_member() -> None:
    t = await table(("haske", "Old Haske"))
    shown = str((await t.panel("/party")).model_dump())
    assert "Mira" in shown and "Old Haske" in shown


async def test_luck_arms_the_next_roll_and_puts_it_away_again() -> None:
    from taleweaver_protocol import Notice, StatusLine

    t = await table()
    notice, status = await t.run("/luck")
    assert isinstance(notice, Notice) and "next roll is lucky" in notice.text
    assert isinstance(status, StatusLine) and status.lucky and status.luck == 3
    notice, status = await t.run("/luck")
    assert isinstance(notice, Notice) and "put away" in notice.text
    assert isinstance(status, StatusLine) and not status.lucky
    async with memory_uow_factory(t.m.store)() as uow:
        state = await uow.games.get_state(t.game_id)
        await uow.games.save_state(state.model_copy(update={"luck": 0}))
        await uow.commit()
    assert "no luck left" in (await t.error("/luck")).message


async def test_the_journal_shows_steps_and_standing_and_the_codex_who_belongs_where() -> None:
    t = await world_table()
    async with memory_uow_factory(t.m.store)() as uow:
        wagons = await uow.entities.get(t.game_id, "wagons")
        steps = (
            QuestStep(text="Find the ferryman", done=True),
            QuestStep(text="Cross the marsh"),
            QuestStep(text="Ask the Smuggler"),  # names a secret: never shown
        )
        await uow.entities.put(wagons.model_copy(update={"steps": steps}))
        guild = await uow.entities.get(t.game_id, "guild")
        await uow.entities.put(guild.model_copy(update={"attitude": Attitude.UNFRIENDLY}))
        for id in ("haske", "smuggler"):
            person = await uow.entities.get(t.game_id, id)
            await uow.entities.put(person.model_copy(update={"faction_id": "guild"}))
        await uow.commit()
    journal = await t.panel("/journal")
    no_secrets(journal)
    at = journal.rows.index(("Find the Wagons", "about Find the Wagons"))
    assert journal.rows[at + 1 : at + 3] == [
        ("· Find the ferryman", "done"),
        ("· Cross the marsh", "to do"),
    ]
    assert journal.rows[-2:] == [("Standing", ""), ("The Guild", "unfriendly")]
    guild_entry = await t.panel("/codex guild")
    no_secrets(guild_entry)
    assert ("Standing", "unfriendly") in guild_entry.rows
    assert ("Members", "Old Haske") in guild_entry.rows  # the smuggler is still a secret
    assert ("Faction", "The Guild") in (await t.panel("/codex haske")).rows
    assert ("· Cross the marsh", "to do") in (await t.panel("/codex wagons")).rows
