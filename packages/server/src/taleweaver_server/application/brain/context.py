"""The context a role reads: stable system blocks, and the world in budgeted sections."""

from collections.abc import Sequence
from dataclasses import dataclass

from taleweaver_engine.character import CharacterSheet, current_hp_mp, sheet_stats
from taleweaver_engine.content import Item

from taleweaver_server.domain.llm import SystemBlock
from taleweaver_server.domain.models import Game
from taleweaver_server.domain.plan import TurnRecord
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus

from .prompts import RULES, premise, turn_asked
from .state import TurnState

CHARS_PER_TOKEN = 4
RECENT_TURNS = 6
CUT = "…"


@dataclass(frozen=True)
class Budgets:
    """Token budgets per section (a token is counted as four characters)."""

    party: int = 1200
    place: int = 400
    people: int = 800
    threads: int = 600
    factions: int = 300
    bag: int = 300
    summaries: int = 600
    facts: int = 800
    recent: int = 3000


@dataclass(frozen=True)
class Remembered:
    """What memory brings to a turn: recent scene summaries and the facts that matter here."""

    summaries: tuple[str, ...] = ()
    facts: tuple[tuple[str, bool], ...] = ()  # (text, secret)


def _cut(text: str, tokens: int) -> str:
    most = tokens * CHARS_PER_TOKEN
    return text if len(text) <= most else text[: most - 1] + CUT


def _mark(entity: Entity) -> str:
    return "[secret] " if entity.secret else ""


def told(turn: TurnRecord) -> str:
    """What a past turn answered, then its narration: the player's words fenced."""
    return f"{turn_asked(turn)}\n{turn.narration}"


def _sheet_line(sheet: CharacterSheet, state: TurnState) -> str:
    stats = sheet_stats(sheet, state.registry)
    hp, mp = current_hp_mp(sheet, stats)
    attrs = ", ".join(f"{k} {v}" for k, v in sheet.attributes.model_dump().items())
    skills = ", ".join(f"{k} {v}" for k, v in sheet.skills.items()) or "none"
    abilities = ", ".join(sheet.abilities) or "none"
    worn = ", ".join(f"{slot}: {item}" for slot, item in sheet.equipment.items()) or "nothing"
    return (
        f"- {sheet.id}: {sheet.name}, level {sheet.level}, HP {hp}/{stats.max_hp}, "
        f"MP {mp}/{stats.max_mp}\n  {attrs}; skills: {skills}; abilities: {abilities}; "
        f"wearing: {worn}"
    )


def _member_of(entity: Entity) -> str:
    return f", of {entity.faction_id}" if entity.faction_id else ""


def _trades(entity: Entity, state: TurnState) -> str:
    """A merchant's wares, as the GM sees them: " · trades: Potion \u00d73"."""
    if entity.shop is None:
        return ""
    names = []
    for item_id, count in entity.shop.items():
        item = state.registry.find(Item, item_id)
        names.append(f"{item.name if item else item_id} \u00d7{count}")
    return f" · trades: {', '.join(sorted(names))}" if names else " · trades"


class ContextBuilder:
    def __init__(self, budgets: Budgets = Budgets()) -> None:
        self._budgets = budgets

    def system(self, game: Game, instructions: str) -> tuple[SystemBlock, ...]:
        """Rules, the role, then the game's setting: the same bytes all game long."""
        setting = (
            f"# This game: {game.title}\n\nPremise: {premise(game.premise)}\n"
            f"Currency: {game.currency}\n\n# Setting guide\n\n{game.setting}"
        )
        return (SystemBlock(RULES), SystemBlock(instructions), SystemBlock(setting, cache=True))

    def world(
        self, state: TurnState, recent: Sequence[TurnRecord], memory: Remembered = Remembered()
    ) -> str:
        b = self._budgets
        clock = state.state.clock
        sections: list[tuple[str, str]] = [
            ("Time", f"Day {clock.day}, {clock.hour:02d}:00"),
            ("Party", _cut(self._party(state), b.party)),
            ("Bag", _cut(self._bag(state), b.bag)),
            ("Place", _cut(self._place(state), b.place)),
            ("People here", _cut(self._people(state), b.people)),
            ("Threads and quests", _cut(self._threads(state), b.threads)),
            ("Factions", _cut(self._factions(state), b.factions)),
            ("Story so far", _cut("\n".join(memory.summaries) or "nothing yet", b.summaries)),
            ("Relevant facts", self._facts(memory, b.facts)),
            ("Recent turns", self._recent(recent, b.recent)),
        ]
        return "\n\n".join(f"## {name}\n{body}" for name, body in sections)

    def _party(self, state: TurnState) -> str:
        return "\n".join(_sheet_line(sheet, state) for sheet in state.party.values())

    def _bag(self, state: TurnState) -> str:
        def name(item_id: str) -> str:
            item = state.registry.find(Item, item_id)
            return item.name if item else item_id

        lines = [f"- {i}: {name(i)} x{n}" for i, n in state.inventory.items()]
        lines.append(f"Purse: {state.state.coins} {state.game.currency}")
        return "\n".join(lines)

    def _place(self, state: TurnState) -> str:
        here = state.entities.get(state.state.location_id or "")
        lines = [f"{_mark(here)}{here.id}: {here.name} — {here.summary}" if here else "nowhere yet"]
        elsewhere = [
            f"{_mark(e)}{e.id} ({e.name})"
            for e in self._of(state, EntityKind.PLACE)
            if here is None or e.id != here.id
        ]
        if elsewhere:
            lines.append("Elsewhere: " + ", ".join(elsewhere))
        return "\n".join(lines)

    def _people(self, state: TurnState) -> str:
        here = state.state.location_id
        lines = [
            f"- {_mark(e)}{e.id}: {e.name} ({e.attitude or 'no attitude'}"
            f"{', has a sheet' if e.sheet else ''}{_member_of(e)}) — {e.summary}"
            f"{_trades(e, state)}"
            for e in self._of(state, EntityKind.PERSON)
            if here is not None and e.place_id == here and e.id not in state.party
        ]
        return "\n".join(lines) or "no one"

    def _threads(self, state: TurnState) -> str:
        lines = []
        for e in state.entities.values():
            if e.kind in (EntityKind.THREAD, EntityKind.QUEST) and e.status == EntityStatus.ACTIVE:
                lines.append(f"{_mark(e)}{e.id}: {e.name} ({e.kind}) — {e.summary}")
                lines += [f"  [{'x' if s.done else ' '}] {s.text}" for s in e.steps]
        return "\n".join(lines) or "none"

    def _factions(self, state: TurnState) -> str:
        lines = [
            f"- {_mark(e)}{e.id}: {e.name} (standing: {e.attitude or 'neutral'}) — {e.summary}"
            for e in self._of(state, EntityKind.FACTION)
        ]
        return "\n".join(lines) or "none"

    @staticmethod
    def _facts(memory: Remembered, tokens: int) -> str:
        """Whole lines, most relevant first, as many as the budget holds."""
        most, used, lines = tokens * CHARS_PER_TOKEN, 0, []
        for text, secret in memory.facts:
            line = f"- {'[secret] ' if secret else ''}{text}"
            if used + len(line) + 1 > most:
                break
            lines.append(line)
            used += len(line) + 1
        return "\n".join(lines) or "none yet"

    @staticmethod
    def _of(state: TurnState, kind: EntityKind) -> list[Entity]:
        return [e for e in state.entities.values() if e.kind == kind and e.status != "gone"]

    @staticmethod
    def _recent(turns: Sequence[TurnRecord], tokens: int) -> str:
        """The newest turns that fit, oldest first; the newest alone is cut if it must be."""
        most, used = tokens * CHARS_PER_TOKEN, 0
        kept: list[str] = []
        for turn in reversed(turns[-RECENT_TURNS:]):
            text = told(turn)
            if used + len(text) > most:
                if not kept:
                    kept.append(_cut(text, tokens))
                break
            kept.append(text)
            used += len(text) + 2
        return "\n\n".join(reversed(kept)) or "none yet"
