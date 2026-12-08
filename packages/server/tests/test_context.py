from brain_builders import turn_state
from builders import at
from taleweaver_server.application.brain.context import Budgets, ContextBuilder
from taleweaver_server.application.brain.lookups import FindContent, LookUpEntity, lookup_tools
from taleweaver_server.application.brain.prompts import (
    decide_instructions,
    narrate_instructions,
    opening_instructions,
)
from taleweaver_server.domain.models import GameOptions, RollFrequency
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.world import Entity, EntityKind


def test_system_blocks_are_stable_and_cache_the_setting() -> None:
    s = turn_state()
    builder = ContextBuilder()
    first = builder.system(s.game, decide_instructions(s.game.options))
    assert first == builder.system(s.game, decide_instructions(s.game.options))
    assert [b.cache for b in first] == [False, False, True]
    assert s.game.premise in first[-1].text and s.game.setting in first[-1].text


def with_secret_quest():  # type: ignore[no-untyped-def]
    s = turn_state()
    s.entities["lost-wagons"] = Entity(
        game_id=s.game.id,
        id="lost-wagons",
        kind=EntityKind.QUEST,
        name="The Lost Wagons",
        summary="the caravan was robbed by the ferryman",
        secret=True,
        created_turn=0,
        updated_turn=0,
    )
    return s


def section(text: str, name: str) -> str:
    return text.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]


def test_world_sections_and_secret_marks() -> None:
    text = ContextBuilder().world(with_secret_quest(), [])
    for needle in ("## Time", "Day 1, 08:00", "## Party", "Mira", "## Bag", "potion", "## Place"):
        assert needle in text, needle
    assert "wendt" in section(text, "Place")
    assert "Old Haske" in section(text, "People here")
    quests = section(text, "Threads and quests")
    assert any(line.startswith("[secret] ") for line in quests.splitlines()), quests


def turn(n: int) -> TurnRecord:
    return TurnRecord(
        game_id=turn_state().game.id,
        number=n,
        kind="action",
        player_input=f"act {n}",
        plans=(),
        results=(),
        narration="x" * 150,
        created_at=at(n),
    )


def test_recent_turns_drop_oldest_over_budget() -> None:
    recent = section(
        ContextBuilder(Budgets(recent=50)).world(turn_state(), [turn(1), turn(2), turn(3)]),
        "Recent turns",
    )
    assert "act 3" in recent and "act 2" not in recent and "act 1" not in recent
    everything = section(ContextBuilder().world(turn_state(), [turn(1), turn(2)]), "Recent turns")
    assert everything.index("act 1") < everything.index("act 2")


def test_long_sections_are_cut_at_their_budget() -> None:
    s = turn_state()
    for i in range(40):
        s.entities[f"q{i}"] = Entity(
            game_id=s.game.id,
            id=f"q{i}",
            kind=EntityKind.QUEST,
            name=f"Quest {i}",
            summary="y" * 60,
            created_turn=0,
            updated_turn=0,
        )
    quests = section(ContextBuilder(Budgets(threads=100)).world(s, []), "Threads and quests")
    assert len(quests) <= 400 + 1 and quests.rstrip().endswith("…")


def test_roll_frequency_and_suggestions_switches() -> None:
    sentences = {
        RollFrequency.FEW: "Roll only when failure would really matter.",
        RollFrequency.NORMAL: "Roll when the outcome is uncertain.",
        RollFrequency.MANY: "Roll for most actions with any risk.",
    }
    for rolls, sentence in sentences.items():
        assert sentence in decide_instructions(GameOptions(rolls=rolls))
    assert "[[suggestions]]" not in narrate_instructions(GameOptions(suggestions=False))
    assert "[[suggestions]]" in narrate_instructions(GameOptions(suggestions=True))
    assert "Polish" in narrate_instructions(GameOptions(narration_language="Polish"))
    polish = GameOptions(narration_language="Polish")
    for planning in (decide_instructions(polish), opening_instructions(polish)):
        # names, summaries, steps and a refused fate are read by the player too
        assert "Write everything the player will read in Polish" in planning
        assert "quest steps" in planning and "refused fate" in planning
        assert "Ids stay lowercase a-z" in planning
    assert "move_party" in opening_instructions(GameOptions())


async def test_lookups_find_and_describe() -> None:
    find, describe = lookup_tools(with_secret_quest())
    assert (find.name, describe.name) == ("find_content", "look_up_entity")
    found = await find.run(FindContent(kind="item", words="pot"))
    assert found.startswith("potion — Potion (item")
    assert "sword" not in found
    assert await find.run(FindContent(kind="any", words="zzz")) == "nothing matches"
    assert "neutral" in await describe.run(LookUpEntity(id="haske"))
    assert "secret" in await describe.run(LookUpEntity(id="lost-wagons"))
    assert await describe.run(LookUpEntity(id="zed")) == "no entity 'zed'"


def test_world_has_story_so_far_and_relevant_facts() -> None:
    from taleweaver_server.application.brain.context import Remembered

    memory = Remembered(
        summaries=("Mira reached Wendt.", "Haske took her across."),
        facts=(("Haske owes the guild money", False), ("Haske sank the wagons", True)),
    )
    text = ContextBuilder().world(turn_state(), [], memory)
    story = section(text, "Story so far")
    assert story.index("Mira reached Wendt.") < story.index("Haske took her across.")
    facts = section(text, "Relevant facts")
    assert "- Haske owes the guild money" in facts and "- [secret] Haske sank the wagons" in facts
    assert text.index("## Relevant facts") < text.index("## Recent turns")
    empty = ContextBuilder().world(turn_state(), [])
    assert section(empty, "Story so far").strip() == "nothing yet"
    long = Remembered(facts=tuple((f"fact {i} " + "z" * 50, False) for i in range(80)))
    cut = section(ContextBuilder(Budgets(facts=50)).world(turn_state(), [], long), "Relevant facts")
    assert len(cut) <= 200 and all(line.startswith("- fact ") for line in cut.splitlines())


async def test_recall_lookup() -> None:
    from taleweaver_server.application.brain.lookups import Recall
    from taleweaver_server.domain.memory import MemoryDoc

    async def search(query: str) -> list[MemoryDoc]:
        if "guild" not in query:
            return []
        return [
            MemoryDoc(
                id=turn_state().game.id,
                game_id=turn_state().game.id,
                kind="fact",
                fact_id=None,
                text="Haske owes the guild money",
                secret=True,
                turn_from=3,
                turn_to=3,
                created_at=at(3),
            )
        ]

    tools = lookup_tools(turn_state(), search)
    recall = next(t for t in tools if t.name == "recall")
    assert (
        await recall.run(Recall(query="the guild"))
        == "- [secret] Haske owes the guild money (turn 3)"
    )
    assert await recall.run(Recall(query="zzz")) == "nothing remembered"
    assert [t.name for t in lookup_tools(turn_state())] == ["find_content", "look_up_entity"]


def test_a_merchants_line_lists_their_wares() -> None:
    state = turn_state()
    haske = state.entities["haske"]
    state.entities["haske"] = haske.model_copy(update={"shop": {"sword": 1, "potion": 3}})
    people = section(ContextBuilder().world(state, []), "People here")
    assert "trades: Potion \u00d73, Sword \u00d71" in people
    state.entities["haske"] = haske.model_copy(update={"shop": {}})
    assert section(ContextBuilder().world(state, []), "People here").rstrip().endswith("· trades")
