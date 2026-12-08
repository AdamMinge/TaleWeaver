"""What the party knows: journal, codex, places, a close look, and their own memory.

Every view starts from `known(world)`: the entities that aren't secret. Facts and memory
come back with `secrets=False` or are filtered the same way. A revealed entity shows.
"""

import asyncio
import logging
from collections.abc import Sequence

from taleweaver_engine.content import Item
from taleweaver_engine.economy.haggle import Attitude
from taleweaver_protocol import Panel

from taleweaver_server.domain.memory import search_words
from taleweaver_server.domain.world import Entity, EntityKind, EntityStatus, names_a_secret

from .command_base import CommandContext, CommandError, PanelCommand, echo, member
from .games import GameWorld
from .pictures.making import PICTURED
from .pictures.paths import game_picture
from .views import item_rows, sheet_panel

log = logging.getLogger(__name__)

QUERY_EMBED_SECONDS = 2.0
RECALL_LIMIT = 8
NOTHING = ("—", "nothing yet")
_GROUPS = (
    (EntityKind.PERSON, "People"),
    (EntityKind.PLACE, "Places"),
    (EntityKind.FACTION, "Factions"),
)


def known(world: GameWorld) -> list[Entity]:
    """Everything the party knows of: the entities that aren't secret."""
    return [e for e in world.entities if not e.secret]


def spoils(text: str, world: GameWorld) -> bool:
    """Text that names a secret entity, whatever its own flag says: never shown."""
    return names_a_secret(text, world.entities)


def _told(text: str, world: GameWorld) -> str:
    """A summary as the player may see it: empty when it would give a secret away."""
    return "" if spoils(text, world) else text


def _first_line(text: str) -> str:
    return text.strip().splitlines()[0] if text.strip() else ""


def _match(entities: Sequence[Entity], wanted: str) -> Entity | None:
    """By id or name: exact, then prefix, then anywhere in the name."""
    q = wanted.lower()
    for test in (
        lambda e: q in (e.id, e.name.lower()),
        lambda e: e.id.startswith(q) or e.name.lower().startswith(q),
        lambda e: q in e.name.lower(),
    ):
        found = [e for e in entities if test(e)]
        if found:
            return found[0]
    return None


def _name_of(world: GameWorld, entity_id: str | None) -> str | None:
    found = next((e for e in known(world) if e.id == entity_id), None)
    return found.name if found else None


# --- journal, codex, places -----------------------------------------------------------


def journal_panel(world: GameWorld) -> Panel:
    leads = [e for e in known(world) if e.kind in (EntityKind.QUEST, EntityKind.THREAD)]
    rows: list[tuple[str, str]] = []
    for kind, heading in ((EntityKind.QUEST, "Quests"), (EntityKind.THREAD, "Leads")):
        active = [e for e in leads if e.kind == kind and e.status == EntityStatus.ACTIVE]
        if active:
            rows.append((heading, ""))
            for e in active:
                rows.append((e.name, _first_line(_told(e.summary, world))))
                rows += _steps(e, world)
    done = [e for e in leads if e.status in (EntityStatus.RESOLVED, EntityStatus.FAILED)]
    if done:
        rows.append(("Done", ""))
        rows += [
            (
                f"{'✓' if e.status == EntityStatus.RESOLVED else '✗'} {e.name}",
                _first_line(_told(e.summary, world)),
            )
            for e in done
        ]
    factions = [e for e in known(world) if e.kind == EntityKind.FACTION]
    if factions:
        rows.append(("Standing", ""))
        rows += [(e.name, (e.attitude or Attitude.NEUTRAL).value) for e in factions]
    return Panel(panel="journal", title="Journal", rows=rows or [NOTHING])


def _steps(quest: Entity, world: GameWorld) -> list[tuple[str, str]]:
    """A quest's steps as the party may read them: `· Find the ferryman`, done or to do."""
    return [
        (f"· {s.text}", "done" if s.done else "to do")
        for s in quest.steps
        if not spoils(s.text, world)
    ]


def codex_list(world: GameWorld) -> Panel:
    rows: list[tuple[str, str]] = []
    for kind, heading in _GROUPS:
        group = [e for e in known(world) if e.kind == kind]
        if group:
            rows.append((heading, ""))
            rows += [(e.name, _first_line(_told(e.summary, world))) for e in group]
    return Panel(panel="codex", title="Codex", rows=rows or [NOTHING])


async def codex_entry(ctx: CommandContext, entity: Entity) -> Panel:
    rows: list[tuple[str, str]] = [("Kind", entity.kind.value)]
    world = ctx.world
    if entity.kind == EntityKind.PERSON and entity.attitude is not None:
        rows.append(("Attitude", entity.attitude.value))
    if entity.kind == EntityKind.PERSON and (faction := _name_of(world, entity.faction_id)):
        rows.append(("Faction", faction))
    if entity.kind == EntityKind.FACTION:
        rows.append(("Standing", (entity.attitude or Attitude.NEUTRAL).value))
        members = [e.name for e in known(world) if e.faction_id == entity.id]
        if members:
            rows.append(("Members", ", ".join(members)))
    where = _name_of(ctx.world, entity.place_id)
    if where:
        rows.append(("Where", where))
    if about := _told(entity.summary, ctx.world):
        rows.append(("About", about))
    rows += _steps(entity, world)
    async with ctx.uow_factory() as uow:
        facts = await uow.memory.facts(ctx.world.game.id, subjects={entity.id})
    rows += [("Known", f.text) for f in facts if not f.secret and not spoils(f.text, ctx.world)]
    picture = (
        game_picture(ctx.world.game.id, "entity", entity.id) if entity.kind in PICTURED else ""
    )
    return Panel(panel="codex", title=entity.name, rows=rows, picture=picture)


async def codex(ctx: CommandContext, args: Sequence[str]) -> Panel:
    if not args:
        return codex_list(ctx.world)
    wanted = " ".join(args)
    entity = _match(known(ctx.world), wanted)
    if entity is None:
        raise CommandError(f"Nothing in the codex matches {echo(wanted)}.")
    return await codex_entry(ctx, entity)


def places_panel(world: GameWorld) -> Panel:
    here = world.state.location_id
    rows: list[tuple[str, str]] = []
    for place in (e for e in known(world) if e.kind == EntityKind.PLACE):
        label = f"{place.name} (here)" if place.id == here else place.name
        rows.append((label, _first_line(_told(place.summary, world))))
        rows += [
            (f"· {p.name}", p.attitude.value if p.attitude else "")
            for p in known(world)
            if p.kind == EntityKind.PERSON and p.place_id == place.id
        ]
    return Panel(panel="places", title="Places", rows=rows or [NOTHING])


# --- look and recall --------------------------------------------------------------------


def item_text(item: Item, world: GameWorld) -> list[tuple[str, str]]:
    return item_rows(item, world.registry)


def _held(world: GameWorld) -> list[Item]:
    ids = list(world.inventory) + [i for s in world.party for i in s.equipment.values()]
    items = [world.registry.find(Item, i) for i in dict.fromkeys(ids)]
    return [i for i in items if i is not None]


async def look(ctx: CommandContext, args: Sequence[str]) -> Panel:
    if not args:
        raise CommandError("Look at what? Try /look <name>.")
    wanted = " ".join(args)
    entity = _match(known(ctx.world), wanted)
    if entity is not None:
        return await codex_entry(ctx, entity)
    try:
        return sheet_panel(ctx.world, member(ctx.world, args))
    except CommandError:
        pass
    q = wanted.lower()
    item = next(
        (i for i in _held(ctx.world) if i.id.startswith(q) or i.name.lower().startswith(q)), None
    )
    if item is None:
        raise CommandError(f"You see no {echo(wanted)} here.")
    return Panel(
        panel="look",
        title=item.name,
        rows=item_text(item, ctx.world),
        picture=game_picture(ctx.world.game.id, "item", item.id),
    )


async def _query_vector(ctx: CommandContext, text: str) -> list[float] | None:
    if ctx.embedder is None:
        return None
    try:
        return await asyncio.wait_for(ctx.embedder.embed_query(text), QUERY_EMBED_SECONDS)
    except Exception:
        log.warning("query embedding failed; recalling by words only")
        return None


async def recall(ctx: CommandContext, args: Sequence[str]) -> Panel:
    query = " ".join(args)
    if not query.strip():
        raise CommandError("Recall what? Try /recall <words>.")
    vector = await _query_vector(ctx, query)
    async with ctx.uow_factory() as uow:
        found = await uow.memory.search(
            ctx.world.game.id, query, vector, limit=RECALL_LIMIT, secrets=False
        )
    rows = [(f"turn {d.turn_to}", d.text) for d in found if not spoils(d.text, ctx.world)]
    rows = rows or [("—", "Nothing comes to mind.")]
    return Panel(panel="recall", title="You recall", rows=rows)


# --- the player's notes, and finding things ------------------------------------------

MAX_NOTE = 500
FIND_PER_SOURCE = 5
FIND_TEXT = 120


async def note(ctx: CommandContext, args: Sequence[str]) -> Panel:
    text = " ".join(args).strip()
    if not text:
        raise CommandError("Note what? Try /note <text>.")
    if len(text) > MAX_NOTE:
        raise CommandError(f"A note can be at most {MAX_NOTE} characters.")
    async with ctx.uow_factory() as uow:
        await uow.lock_game(ctx.world.game.id)
        added = await uow.notes.add(ctx.world.game.id, text, ctx.clock())
        await uow.commit()
    return Panel(panel="notes", title="Notes", rows=[("Noted", f"#{added.number}: {text}")])


async def notes(ctx: CommandContext, args: Sequence[str]) -> Panel:
    async with ctx.uow_factory() as uow:
        mine = await uow.notes.list(ctx.world.game.id)
    rows = [(f"#{n.number}", n.text) for n in mine] or [("—", "no notes yet")]
    return Panel(panel="notes", title="Notes", rows=rows)


async def unnote(ctx: CommandContext, args: Sequence[str]) -> Panel:
    which = " ".join(args).strip().lstrip("#")
    missing = CommandError(f"There's no note #{echo(which)}.")
    if not which.isdecimal():
        raise missing
    async with ctx.uow_factory() as uow:
        await uow.lock_game(ctx.world.game.id)
        removed = await uow.notes.delete(ctx.world.game.id, int(which))
        await uow.commit()
    if not removed:
        raise missing
    return Panel(panel="notes", title="Notes", rows=[("Removed", f"#{int(which)}")])


def _short(text: str) -> str:
    return text if len(text) <= FIND_TEXT else text[: FIND_TEXT - 1] + "…"


async def find(ctx: CommandContext, args: Sequence[str]) -> Panel:
    query = " ".join(args)
    words = search_words(query)
    if not words:
        raise CommandError("Find what? Give a word of three letters or more.")
    game_id = ctx.world.game.id

    def has(text: str) -> bool:
        lowered = text.lower()
        return any(w in lowered for w in words)

    async with ctx.uow_factory() as uow:
        mine = [n.text for n in await uow.notes.list(game_id) if has(n.text)]
        memory = await uow.memory.search(game_id, query, None, limit=FIND_PER_SOURCE, secrets=False)
        story = await uow.story.search(game_id, words, limit=FIND_PER_SOURCE * 4)
    codex_hits = [
        f"{e.name}: {_told(e.summary, ctx.world)}"
        for e in known(ctx.world)
        if has(f"{e.name} {_told(e.summary, ctx.world)}")
    ]
    told = [b.text for b in story if b.kind in ("narration", "dialogue")]  # every word
    sources = (
        ("note", mine),
        ("codex", codex_hits),
        ("memory", [d.text for d in memory if not spoils(d.text, ctx.world)]),
        ("story", told),
    )
    rows = [(name, _short(text)) for name, texts in sources for text in texts[:FIND_PER_SOURCE]]
    return Panel(
        panel="find",
        title=f"Found: {echo(query)}",
        rows=rows or [("—", f"Nothing found for {echo(query)}.")],
    )


def knowledge_commands() -> list[PanelCommand]:
    async def journal(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return journal_panel(ctx.world)

    async def places(ctx: CommandContext, args: Sequence[str]) -> Panel:
        return places_panel(ctx.world)

    return [
        PanelCommand("journal", "/journal", "quests and leads", journal),
        PanelCommand("codex", "/codex [name]", "people, places and factions you know", codex),
        PanelCommand("places", "/places", "places you know, and who is there", places),
        PanelCommand("look", "/look <thing>", "a closer look at someone or something", look),
        PanelCommand("recall", "/recall <words>", "what you remember about something", recall),
        PanelCommand("note", "/note <text>", "write yourself a note (the GM never sees it)", note),
        PanelCommand("notes", "/notes", "your notes", notes),
        PanelCommand("unnote", "/unnote <n>", "remove note number n", unnote),
        PanelCommand(
            "find", "/find <words>", "search your notes, the codex, memory and story", find
        ),
    ]
