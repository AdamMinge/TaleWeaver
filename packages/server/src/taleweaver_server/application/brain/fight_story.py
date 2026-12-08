"""The model's part in fights: a tactician plays the bosses, and the aftermath is told.

Both are collaborators of `FightService`, wired in by the composition root. Neither can
fail a fight: the tactician's caller falls back to the rule policy, and an aftermath the
model can't tell becomes a plain summary of the results (already applied by then).
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

from taleweaver_engine.combat import Action, Combatant, CombatEngine
from taleweaver_engine.content import Item
from taleweaver_engine.registry import Registry
from taleweaver_protocol import TurnDone

from taleweaver_server.domain.llm import ChatMessage, LLMClient, LLMError, Prompt, SystemBlock
from taleweaver_server.domain.models import Game, NewBlock, StoredBlock
from taleweaver_server.domain.plan import TurnRecord, _Strict
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import SecretNames

from ..fight import FightEnd, StorySink, Tactician
from ..fight_view import action_label
from ..games import owned_game
from ..metering import SpendLimitError
from ..views import story_block
from .access import ModelAccess
from .context import ContextBuilder
from .narration import LiveFilter, name_speakers, parse_narration
from .prompts import aftermath_instructions, tactician_instructions
from .roles import AFTERMATH, TACTICIAN

log = logging.getLogger(__name__)

OUTCOMES = {
    "victory": "Victory",
    "defeat": "Defeat",
    "fled": "You got away",
    "avoided": "You got past without a fight",
}


class TacticReply(_Strict):
    choice: int  # the number of the legal action to take
    line: str  # a short battle cry, or ""


def _combatant_line(c: Combatant) -> str:
    stats = c.stats()
    statuses = ", ".join(s.status.name for s in c.statuses) or "none"
    state = "down" if not c.alive else f"HP {c.hp}/{stats.max_hp}, MP {c.mp}/{stats.max_mp}"
    return f"- {c.name} ({c.side}): {state}; statuses: {statuses}"


def tactic_message(engine: CombatEngine, boss: Combatant, legal: Sequence[Action]) -> str:
    sheet = boss.sheet
    abilities = ", ".join(engine.abilities_of(boss)) or "none"
    everyone = "\n".join(_combatant_line(c) for c in engine.state.combatants)
    actions = "\n".join(f"{i}. {action_label(engine, boss, a)}" for i, a in enumerate(legal))
    return (
        f"## The boss\n{boss.name}, level {sheet.level}; abilities: {abilities}\n\n"
        f"## In the fight\n{everyone}\n\n## Legal actions\n{actions}"
    )


def make_tactician(
    llm: LLMClient,
    models: tuple[str, str],
    check: Callable[[], Awaitable[None]] | None = None,
    *,
    language: str = "English",
) -> Tactician:
    """A boss's pick by the model, its battle cry in `language`; `check` (the spend limit)
    runs before each call."""
    system = (SystemBlock(tactician_instructions(language)),)

    async def pick(engine: CombatEngine, boss: Combatant, legal: list[Action]) -> tuple[int, str]:
        if check is not None:
            await check()
        prompt = Prompt(system, (ChatMessage("user", tactic_message(engine, boss, legal)),))
        reply = await llm.structured(TACTICIAN.call(models), prompt, TacticReply)
        return reply.value.choice, reply.value.line

    return pick


def _item_name(registry: Registry, item_id: str) -> str:
    item = registry.find(Item, item_id)
    return item.name if item is not None else item_id


def result_lines(end: FightEnd, registry: Registry, currency: str) -> list[str]:
    """What the player gains, one line each: "+25 XP", "+1 Potion", "+5 crowns"."""
    lines = [f"+{end.xp} XP"] if end.xp else []
    lines += [f"+1 {_item_name(registry, item)}" for item in end.loot]
    if end.coins:
        lines.append(f"+{end.coins} {currency}")
    return lines + list(end.level_ups)


def plain_summary(end: FightEnd, registry: Registry, currency: str) -> str:
    """The aftermath when the model can't tell it: "Victory. +25 XP, +1 Potion, +5 coins." """
    gains = ", ".join(result_lines(end, registry, currency))
    fallen = f" Fallen: {', '.join(end.fallen)}." if end.fallen else ""
    over = " The story ends here." if end.game_over else ""
    return f"{OUTCOMES[end.outcome]}.{f' {gains}.' if gains else ''}{fallen}{over}"


def aftermath_message(end: FightEnd, registry: Registry, currency: str) -> str:
    loot = ", ".join(_item_name(registry, i) for i in end.loot) or "nothing"
    log_lines = "\n".join(f"- {line}" for line in end.log)
    return (
        f"## How the fight ended\n{end.outcome}\n\n"
        f"## The foes\n{', '.join(end.foes)}\n\n"
        f"## What the party gained\nXP: {end.xp}\nLevel-ups: {', '.join(end.level_ups) or 'none'}"
        f"\nLoot: {loot}\nCoin: {end.coins} {currency}\n\n"
        f"## Who fell\n{', '.join(end.fallen) or 'no one'}"
        f"{' (the hero is dead: the story ends)' if end.game_over else ''}\n\n"
        f"## The fight's last moments\n{log_lines}\n\n"
        "Do not change these outcomes."
    )


async def narrate_aftermath(  # noqa: PLR0913, PLR0917 - the aftermath's whole context
    uow: UnitOfWork,
    game: Game,
    end: FightEnd,
    sink: StorySink,
    llm: LLMClient | None,  # None: no model, the plain summary (test mode)
    models: tuple[str, str],
    *,
    clock: Clock,
    builder: ContextBuilder | None = None,
    check: Callable[[], Awaitable[None]] | None = None,
) -> tuple[list[StoredBlock], list[str]]:
    """Tell the aftermath (streamed), then store it as a turn of kind "fight"."""
    registry = await uow.content.registry(game.id)
    state = await uow.games.get_state(game.id)
    number = state.turn + 1
    lines = [NewBlock(kind="change", text=t) for t in result_lines(end, registry, game.currency)]
    if end.roll is not None:  # the try that avoided it
        lines.insert(0, NewBlock(kind="roll", text=end.log[0], tone="good", roll=end.roll))
    builder = builder or ContextBuilder()
    prompt = Prompt(
        builder.system(game, aftermath_instructions(game.options)),
        (ChatMessage("user", aftermath_message(end, registry, game.currency)),),
    )
    entities = await uow.entities.list(game.id)
    secrets = SecretNames(entities)
    live = LiveFilter(secrets)

    async def on_text(chunk: str) -> None:
        if shown := live.feed(chunk):
            await sink.chunk(shown)

    narration = plain_summary(end, registry, game.currency)
    blocks: list[NewBlock] = [NewBlock(kind="system", text=narration)]
    suggestions: list[str] = []
    if llm is not None:
        try:
            if check is not None:
                await check()
            told = await llm.stream_text(AFTERMATH.call(models), prompt, on_text)
            narration = secrets.redact(told.text)
            if rest := live.flush():
                await sink.chunk(rest)
            blocks, suggestions = parse_narration(narration)
            blocks = name_speakers(blocks, await uow.party.members(game.id), entities)
        except (LLMError, SpendLimitError):
            log.warning("the aftermath could not be told; storing a plain summary")
            narration = plain_summary(end, registry, game.currency)
            blocks, suggestions = [NewBlock(kind="system", text=narration)], []
    now = clock()
    stored = await uow.story.append(game.id, number, [*lines, *blocks], now)
    await uow.turns.add(
        TurnRecord(
            game_id=game.id,
            number=number,
            kind="fight",
            player_input="",
            plans=(),
            results=(),
            narration=narration,
            created_at=now,
        )
    )
    await uow.games.save_state(
        (await uow.games.get_state(game.id)).model_copy(update={"turn": number})
    )
    await uow.games.touch(game.id, now)
    return stored, suggestions


class FightStory:
    """The tactician and the aftermath for `FightService`, metered per player."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        access: ModelAccess | None,  # None: no model (test mode): a plain aftermath
        clock: Clock,
        builder: ContextBuilder | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._access = access
        self._clock = clock
        self._builder = builder or ContextBuilder()

    def tactician(self, owner_id: UUID, game: Game) -> Tactician:
        """Boss moves for this game's fight, with the game's models (read once, here)."""

        access = self._access
        if access is None:
            raise RuntimeError("no tactician without a model")  # wiring never asks for one

        async def check() -> None:
            await access.check(owner_id)

        return make_tactician(
            access.llm(owner_id, game.id),
            access.models(game),
            check,
            language=game.options.narration_language,
        )

    async def aftermath(
        self, game_id: UUID, owner_id: UUID, end: FightEnd, sink: StorySink
    ) -> None:
        access = self._access

        async def check() -> None:
            if access is not None:
                await access.check(owner_id)

        try:
            async with self._uow_factory() as uow:
                await uow.lock_game(game_id)
                game = await owned_game(uow, game_id, owner_id)
                stored, suggestions = await narrate_aftermath(
                    uow,
                    game,
                    end,
                    sink,
                    access.llm(owner_id, game_id) if access else None,
                    access.models(game) if access else ("", ""),
                    clock=self._clock,
                    builder=self._builder,
                    check=check,
                )
                await uow.commit()
        except Exception:  # the fight's results are already kept
            log.exception("the aftermath was not recorded")
            return
        try:
            for block in stored:
                await sink.send(story_block(block))
            await sink.send(TurnDone(suggestions=suggestions))
        except Exception:
            log.debug("the aftermath was not delivered")
