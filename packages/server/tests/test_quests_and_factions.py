"""Quests with steps the party can follow, and factions whose standing reaches their
members: what the GM's operations change, and what the player reads of it."""

from typing import Any

from brain_builders import plan, turn_state
from taleweaver_engine.economy.haggle import Attitude
from taleweaver_server.application.brain.context import ContextBuilder
from taleweaver_server.application.brain.resolve import resolve
from taleweaver_server.application.brain.state import TurnState
from taleweaver_server.domain.world import MAX_STEPS, Entity, EntityKind, EntityStatus, leaning


def world(**more: Any) -> TurnState:
    s = turn_state()

    def add(id: str, kind: EntityKind, name: str, **fields: Any) -> None:
        s.entities[id] = Entity(
            game_id=s.game.id,
            id=id,
            kind=kind,
            name=name,
            summary=f"about {name}",
            created_turn=0,
            updated_turn=0,
            **fields,
        )

    add("wagons", EntityKind.QUEST, "The Lost Wagons")
    add("hoard", EntityKind.QUEST, "Hidden Hoard", secret=True)
    add("guild", EntityKind.FACTION, "The River Guild", attitude=Attitude.NEUTRAL)
    add("cult", EntityKind.FACTION, "The Drowned Choir", secret=True)
    for key, value in more.items():
        s.entities[key] = s.entities[key].model_copy(update=value)
    return s


def step(quest: str, text: str, done: bool = False) -> dict[str, Any]:
    return {"op": "quest_step", "quest": quest, "step": text, "done": done}


def lines(r: Any) -> list[str]:
    return [line.text for line in r.lines]


def section(text: str, name: str) -> str:
    return text.split(f"## {name}\n", 1)[1].split("\n\n## ", 1)[0]


def test_a_quest_gains_steps_and_marks_them_done_by_the_same_words() -> None:
    s = world()
    r = resolve(plan(step("wagons", "Find  the ferryman"), step("wagons", "Cross the marsh")), s, 2)
    assert r.errors == ()
    assert lines(r) == [
        "Next for The Lost Wagons: Find the ferryman",
        "Next for The Lost Wagons: Cross the marsh",
    ]
    done = resolve(plan(step("wagons", "find the FERRYMAN", done=True)), s, 3)
    assert lines(done) == ["✓ The Lost Wagons: Find the ferryman"]
    quest = s.entities["wagons"]
    assert [(x.text, x.done) for x in quest.steps] == [
        ("Find the ferryman", True),
        ("Cross the marsh", False),
    ]


def test_a_step_is_refused_when_it_cant_be_kept() -> None:
    s = world()
    resolve(plan(step("wagons", "Find the ferryman", done=True)), s, 2)
    full = [f"step {n}" for n in range(MAX_STEPS - 1)]
    resolve(plan(*(step("wagons", text) for text in full)), s, 2)
    s.entities["over"] = s.entities["wagons"].model_copy(
        update={"id": "over", "status": EntityStatus.RESOLVED, "steps": ()}
    )
    r = resolve(
        plan(
            step("wagons", "Find the ferryman", done=True),
            step("wagons", "one too many"),
            step("guild", "a step"),
            step("over", "a step"),
            step("nowhere", "a step"),
            step("wagons", "   "),
            step("wagons", "Ask about the Hidden Hoard"),
        ),
        s,
        3,
    )
    assert r.errors == (
        "op 0 (quest_step): that step is already done",
        f"op 1 (quest_step): a quest has at most {MAX_STEPS} steps",
        "op 2 (quest_step): 'guild' is not a quest",
        "op 3 (quest_step): the quest 'over' is over",
        "op 4 (quest_step): no entity 'nowhere'",
        "op 5 (quest_step): a step is 1 to 160 characters",
        "op 6 (quest_step): the party would read this step: it can't name a [secret]",
    )
    assert len(s.entities["wagons"].steps) == MAX_STEPS


def test_a_secret_quests_steps_are_silent() -> None:
    s = world()
    r = resolve(plan(step("hoard", "Ask the Drowned Choir")), s, 2)
    assert r.errors == () and r.lines == ()
    assert [x.text for x in s.entities["hoard"].steps] == ["Ask the Drowned Choir"]


def test_standing_with_a_faction_is_an_attitude_the_player_sees_change() -> None:
    s = world()
    r = resolve(
        plan(
            {"op": "change_attitude", "id": "guild", "attitude": "friendly"},
            {"op": "change_attitude", "id": "guild", "attitude": "friendly"},
            {"op": "change_attitude", "id": "cult", "attitude": "hostile"},
            {"op": "change_attitude", "id": "wendt", "attitude": "hostile"},
        ),
        s,
        2,
    )
    assert lines(r) == ["Standing with The River Guild: friendly"]  # once, and not the secret
    assert r.errors == ("op 3 (change_attitude): 'wendt' is not a person or a faction",)
    assert s.entities["guild"].attitude == Attitude.FRIENDLY
    assert s.entities["cult"].attitude == Attitude.HOSTILE


def test_a_faction_is_made_with_a_standing_but_a_place_has_none() -> None:
    def create(id: str, kind: str, attitude: str, template: str = "") -> dict[str, Any]:
        return {
            "op": "create_entity",
            "id": id,
            "kind": kind,
            "name": id.title(),
            "summary": "",
            "secret": False,
            "attitude": attitude,
            "place": "",
            "template": template,
        }

    s = world()
    r = resolve(
        plan(
            create("wardens", "faction", "unfriendly"),
            create("mill", "place", "friendly"),
            create("crows", "faction", "none", template="scout"),
        ),
        s,
        2,
    )
    assert s.entities["wardens"].attitude == Attitude.UNFRIENDLY
    assert r.errors == (
        "op 1 (create_entity): only people and factions have an attitude",
        "op 2 (create_entity): only people have a template",
    )


def test_people_join_and_leave_a_faction() -> None:
    s = world()

    def join(id: str, faction: str) -> dict[str, Any]:
        return {"op": "join_faction", "id": id, "faction": faction}

    r = resolve(plan(join("haske", "guild"), join("haske", "guild")), s, 2)
    assert s.entities["haske"].faction_id == "guild" and r.lines == ()
    assert r.errors == ("op 1 (join_faction): Old Haske already belongs to The River Guild",)
    r = resolve(
        plan(join("haske", "wendt"), join("guild", "guild"), join("haske", ""), join("haske", "")),
        s,
        3,
    )
    assert s.entities["haske"].faction_id is None
    assert r.errors == (
        "op 0 (join_faction): 'wendt' is not a faction",
        "op 1 (join_faction): 'guild' is not a person",
        "op 3 (join_faction): Old Haske belongs to no faction",
    )


def test_a_member_leans_one_step_toward_their_factions_standing() -> None:
    s = world()
    haske, guild = s.entities["haske"], s.entities["guild"]

    def leans(own: Attitude | None, standing: Attitude | None) -> Attitude:
        person = haske.model_copy(update={"attitude": own, "faction_id": "guild"})
        return leaning(person, guild.model_copy(update={"attitude": standing}))

    assert leans(Attitude.NEUTRAL, Attitude.DEVOTED) == Attitude.FRIENDLY
    assert leans(Attitude.FRIENDLY, Attitude.HOSTILE) == Attitude.NEUTRAL
    assert leans(None, Attitude.UNFRIENDLY) == Attitude.UNFRIENDLY
    assert leans(Attitude.FRIENDLY, Attitude.FRIENDLY) == Attitude.FRIENDLY
    assert leans(Attitude.HOSTILE, None) == Attitude.HOSTILE
    assert leaning(haske, None) == Attitude.NEUTRAL


def test_the_gm_sees_steps_factions_and_who_belongs_where() -> None:
    s = world(haske={"faction_id": "guild"})
    resolve(plan(step("wagons", "Find the ferryman", done=True), step("wagons", "Cross")), s, 2)
    text = ContextBuilder().world(s, [])
    quests = section(text, "Threads and quests")
    assert "wagons: The Lost Wagons (quest)" in quests
    assert "  [x] Find the ferryman\n  [ ] Cross" in quests
    factions = section(text, "Factions")
    assert "- guild: The River Guild (standing: neutral) — about The River Guild" in factions
    assert "- [secret] cult: The Drowned Choir (standing: neutral)" in factions
    assert "Old Haske (neutral, has a sheet, of guild)" in section(text, "People here")
