"""Read-only lookups the planning role may call, so ids never have to be in the prompt."""

from collections.abc import Awaitable, Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict
from taleweaver_engine.content import Ability, Archetype, Creature, Item, Skill, Status
from taleweaver_engine.economy.prices import price_of

from taleweaver_server.domain.llm import LookupTool
from taleweaver_server.domain.memory import MemoryDoc

from .state import TurnState

MAX_FOUND = 8
_KINDS: dict[str, type[Item | Ability | Creature | Archetype | Skill | Status]] = {
    "item": Item,
    "ability": Ability,
    "creature": Creature,
    "archetype": Archetype,
    "skill": Skill,
    "status": Status,
}


class FindContent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["any", "item", "ability", "creature", "archetype", "skill", "status"]
    words: str


class LookUpEntity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str


class Recall(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str


MemorySearch = Callable[[str], Awaitable[list[MemoryDoc]]]


def lookup_tools(
    state: TurnState, memory_search: MemorySearch | None = None
) -> tuple[LookupTool, ...]:
    async def find(arg: BaseModel) -> str:
        assert isinstance(arg, FindContent)
        words = arg.words.lower().split()
        kinds = list(_KINDS) if arg.kind == "any" else [arg.kind]
        lines: list[str] = []
        for kind in kinds:
            for entry in state.registry.all_of(_KINDS[kind]):
                haystack = f"{entry.id} {entry.name}".lower()
                if all(w in haystack for w in words):
                    details = [kind]
                    if (level := getattr(entry, "level", None)) is not None:
                        details.append(f"level {level}")
                    if isinstance(entry, Item):
                        details.append(f"price {price_of(entry, state.registry)}")
                    lines.append(f"{entry.id} — {entry.name} ({', '.join(details)})")
        return "\n".join(lines[:MAX_FOUND]) or "nothing matches"

    async def describe(arg: BaseModel) -> str:
        assert isinstance(arg, LookUpEntity)
        e = state.entities.get(arg.id)
        if e is None:
            return f"no entity '{arg.id}'"
        lines = [
            f"{e.id}: {e.name} ({e.kind}, {e.status}){' [secret]' if e.secret else ''}",
            e.summary,
        ]
        if e.attitude:
            lines.append(f"attitude: {e.attitude}")
        if e.place_id:
            lines.append(f"at: {e.place_id}")
        if e.sheet:
            attrs = ", ".join(f"{k} {v}" for k, v in e.sheet.attributes.model_dump().items())
            skills = ", ".join(f"{k} {v}" for k, v in e.sheet.skills.items()) or "none"
            lines.append(f"sheet: level {e.sheet.level}; {attrs}; skills: {skills}")
        return "\n".join(lines)

    tools = (
        LookupTool(
            name="find_content",
            description="Find items, abilities, creatures, archetypes, skills or statuses by "
            'words in their id or name (kind "any" searches them all). Returns ids to use '
            "in operations.",
            input_model=FindContent,
            run=find,
        ),
        LookupTool(
            name="look_up_entity",
            description="Everything known about a person, place, faction, lead or quest, "
            "by its id (secrets included: they are for you only).",
            input_model=LookUpEntity,
            run=describe,
        ),
    )
    if memory_search is None:
        return tools

    async def recall(arg: BaseModel) -> str:
        assert isinstance(arg, Recall)
        found = await memory_search(arg.query)
        lines = [f"- {'[secret] ' if d.secret else ''}{d.text} (turn {d.turn_to})" for d in found]
        return "\n".join(lines) or "nothing remembered"

    return (
        *tools,
        LookupTool(
            name="recall",
            description="Search the game's memory (facts and past scenes) for anything not "
            "in your context. Secrets come back marked: they are for you only.",
            input_model=Recall,
            run=recall,
        ),
    )
