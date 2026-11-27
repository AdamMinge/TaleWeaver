"""Levelling: a staged plan of raises, ranks and abilities, saved all at once or not at all,
the one-point commands, and the camp: the party at a glance."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from taleweaver_engine.character import CharacterSheet
from taleweaver_engine.content import Ability, Item, Skill
from taleweaver_engine.equipment import stat_numbers, usable_outside_combat
from taleweaver_engine.levelling import LevelPlan, apply_plan, spendable
from taleweaver_engine.progression import (
    MAX_ATTRIBUTE,
    MAX_SKILL_RANK,
    ProgressionError,
    learnable,
    xp_to_next,
)
from taleweaver_engine.stats import Attribute
from taleweaver_protocol import (
    CampMember,
    CampView,
    LevelRow,
    LevelUpIntent,
    LevelUpView,
    ScreenState,
    ServerMessage,
)

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import NewBlock, StoredBlock
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory
from taleweaver_server.domain.world import EntityKind

from .command_base import CommandContext, CommandError, echo, member
from .games import GameWorld, closed_reason, world_in
from .gear import hp_mp
from .views import story_block

NOTHING = "Nothing to save."
TIMES = chr(0xD7)  # the multiplication sign


class LevelUpError(DomainError):
    """A level-up that can't be saved; the message is for the player."""


@dataclass(frozen=True)
class Staged:
    """A plan as the player staged it, cleaned of zeros and negatives."""

    raises: dict[str, int]
    ranks: dict[str, int]
    learn: list[str]

    @classmethod
    def of(
        cls, raises: Mapping[str, int], ranks: Mapping[str, int], learn: Sequence[str]
    ) -> "Staged":
        return cls(
            {k: n for k, n in raises.items() if n > 0},
            {k: n for k, n in ranks.items() if n > 0},
            list(dict.fromkeys(learn)),
        )

    def is_empty(self) -> bool:
        return not (self.raises or self.ranks or self.learn)


def _ability_note(ability: Ability) -> str:
    cost = ability.cost
    parts = [f"{cost.mp} MP"] if cost.mp else []
    parts += [f"{cost.hp} HP"] if cost.hp else []
    parts += [f"cooldown {cost.cooldown}"] if cost.cooldown else []
    parts += [ability.description] if ability.description else []
    return " · ".join(parts)


def _plan(staged: Staged) -> LevelPlan:
    """The engine's plan; an unknown attribute is a ProgressionError like any other."""
    raises: dict[Attribute, int] = {}
    for key, n in staged.raises.items():
        if key not in set(Attribute):
            raise ProgressionError(f"unknown attribute: {key!r}")
        raises[Attribute(key)] = n
    return LevelPlan(raises=raises, ranks=staged.ranks, learn=tuple(staged.learn))


def _try(
    sheet: CharacterSheet, staged: Staged, world: GameWorld
) -> tuple[CharacterSheet | None, list[str], str]:
    """(the sheet after the plan, what changed, "") or (None, [], why not)."""
    try:
        after, changes = apply_plan(sheet, _plan(staged), world.registry)
    except ProgressionError as e:
        return None, [], str(e)
    return after, changes, ""


def _member(world: GameWorld, wanted: str) -> CharacterSheet:
    try:
        return member(world, [wanted] if wanted else [])
    except CommandError as e:
        raise LevelUpError(str(e)) from None


def levelup_view(  # noqa: PLR0913 - the plan's whole state
    world: GameWorld,
    member_id: str,
    raises: Mapping[str, int],
    ranks: Mapping[str, int],
    learn: Sequence[str],
    *,
    done: str = "",
) -> LevelUpView:
    sheet = _member(world, member_id)
    staged = Staged.of(raises, ranks, learn)
    after, _, problem = _try(sheet, staged, world)
    used_a, used_s = sum(staged.raises.values()), sum(staged.ranks.values())
    left_a = max(0, sheet.attribute_points - used_a)
    left_s = max(0, sheet.skill_points - used_s)
    left_p = max(0, sheet.ability_picks - len(staged.learn))
    attributes = []
    for attr in Attribute:
        value, n = sheet.attributes.get(attr), staged.raises.get(attr.value, 0)
        capped = value + n >= MAX_ATTRIBUTE
        attributes.append(
            LevelRow(
                id=attr.value,
                name=attr.value.title(),
                value=value,
                staged=n,
                can_add=left_a > 0 and not capped,
                note="max" if capped else "",
            )
        )
    skills = []
    for skill in sorted(world.registry.all_of(Skill), key=lambda s: s.name):
        rank, n = sheet.skills.get(skill.id, 0), staged.ranks.get(skill.id, 0)
        capped = rank + n >= MAX_SKILL_RANK
        skills.append(
            LevelRow(
                id=skill.id,
                name=skill.name,
                value=rank,
                staged=n,
                can_add=left_s > 0 and not capped,
                note="max" if capped else "",
            )
        )
    abilities = []
    for ability_id in learnable(sheet, world.registry):
        ability = world.registry.get(Ability, ability_id)
        n = 1 if ability_id in staged.learn else 0
        abilities.append(
            LevelRow(
                id=ability_id,
                name=ability.name,
                value=0,
                staged=n,
                can_add=left_p > 0 and not n,
                note=_ability_note(ability),
            )
        )
    preview: list[tuple[str, str]] = []
    if after is not None and not staged.is_empty():
        before, later = stat_numbers(sheet, world.registry), stat_numbers(after, world.registry)
        preview = [(k, f"{before[k]} → {later[k]}") for k in before if before[k] != later[k]]
    return LevelUpView(
        member=sheet.id,
        members=[(s.id, s.name) for s in world.party],
        level=sheet.level,
        xp=f"{sheet.xp}/{xp_to_next(sheet.level)}",
        attribute_points=left_a,
        skill_points=left_s,
        ability_picks=left_p,
        attributes=attributes,
        skills=skills,
        abilities=abilities,
        raises=staged.raises,
        ranks=staged.ranks,
        learn=staged.learn,
        preview=preview,
        problem=problem,
        done=done,
    )


async def _save(
    uow: UnitOfWork, world: GameWorld, sheet: CharacterSheet, staged: Staged, clock: Clock
) -> list[StoredBlock]:
    """Apply the whole plan and store its line; LevelUpError when any of it can't be."""
    if staged.is_empty():
        raise LevelUpError(NOTHING)
    after, changes, problem = _try(sheet, staged, world)
    if after is None:
        raise LevelUpError(problem)
    await uow.party.save(world.game.id, after)
    line = f"{sheet.name}: {', '.join(changes)}."
    return await uow.story.append(
        world.game.id, world.state.turn, [NewBlock(kind="change", text=line)], clock()
    )


@dataclass(frozen=True)
class LevelUpStep:
    screen: ScreenState
    blocks: list[StoredBlock]


class LevelUpService:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def act(self, game_id: UUID, owner_id: UUID, intent: LevelUpIntent) -> LevelUpStep:
        staged = Staged.of(intent.raises, intent.ranks, intent.learn)
        async with self._uow_factory() as uow:
            await uow.lock_game(game_id)
            world = await world_in(uow, game_id, owner_id)
            if reason := closed_reason(world):
                raise LevelUpError(reason)
            sheet = _member(world, intent.member)
            if intent.action == "look":
                view = levelup_view(world, sheet.id, staged.raises, staged.ranks, staged.learn)
                return LevelUpStep(ScreenState(screen="levelup", view=view), [])
            blocks = await _save(uow, world, sheet, staged, self._clock)
            world = await world_in(uow, game_id, owner_id)
            await uow.commit()
        view = levelup_view(world, sheet.id, {}, {}, [], done=blocks[0].text)
        return LevelUpStep(ScreenState(screen="levelup", view=view), blocks)


# --- the camp --------------------------------------------------------------------------


def camp_view(world: GameWorld) -> CampView:
    members = []
    for sheet in world.party:
        hp, mp = hp_mp(sheet, world)
        members.append(
            CampMember(
                id=sheet.id,
                name=sheet.name,
                level=sheet.level,
                hp=hp,
                mp=mp,
                xp=f"{sheet.xp}/{xp_to_next(sheet.level)}",
                points=spendable(sheet, world.registry),
                down=sheet.hp == 0,
            )
        )
    clock = world.state.clock
    place = next(
        (
            e.name
            for e in world.entities
            if e.id == world.state.location_id and e.kind == EntityKind.PLACE and not e.secret
        ),
        "",
    )
    usable = []
    for item_id, n in world.inventory.items():
        item = world.registry.find(Item, item_id)
        if item is not None and n > 0 and usable_outside_combat(item):
            usable.append(item.name if n == 1 else f"{item.name} {TIMES}{n}")
    return CampView(
        members=members,
        when=f"Day {clock.day}, {clock.hour:02d}:00",
        place=place,
        usable=sorted(usable),
    )


# --- commands -------------------------------------------------------------------------


def _open(ctx: CommandContext) -> None:
    if reason := closed_reason(ctx.world):
        raise CommandError(reason)


@dataclass(frozen=True)
class LevelUpCommand:
    name: str = "levelup"
    usage: str = "/levelup [who]"
    help: str = "spend attribute, skill and ability points"
    aliases: tuple[str, ...] = ()
    admin_only: bool = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        _open(ctx)
        sheet = member(ctx.world, args)
        return [ScreenState(screen="levelup", view=levelup_view(ctx.world, sheet.id, {}, {}, []))]


@dataclass(frozen=True)
class CampCommand:
    name: str = "camp"
    usage: str = "/camp"
    help: str = "the party at a glance: gear, level up or rest"
    aliases: tuple[str, ...] = ()
    admin_only: bool = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        _open(ctx)
        return [ScreenState(screen="camp", view=camp_view(ctx.world))]


MAX_NAMED = 6  # names listed when a prefix fits several


def _pick(wanted: str, options: Sequence[tuple[str, str]], what: str) -> str:
    """An id from (id, name) pairs, by id or name: an exact match, else the one prefix
    match; several prefix matches are asked about, never guessed (a point is permanent)."""
    q = wanted.strip().lower()
    exact = [i for i, n in options if q in (i.lower(), n.lower())]
    if exact:
        return exact[0]
    found = [(i, n) for i, n in options if i.lower().startswith(q) or n.lower().startswith(q)]
    if len(found) == 1:
        return found[0][0]
    if found:
        names = sorted(n for _, n in found)
        more = ", …" if len(names) > MAX_NAMED else ""
        raise CommandError(f"Which {what}? {', '.join(names[:MAX_NAMED])}{more}")
    raise CommandError(f"There's no {what} called {echo(wanted)}.")


@dataclass(frozen=True)
class SpendCommand:
    """`/raise`, `/train` and `/learn`: one point, spent at once."""

    name: str
    usage: str
    help: str
    aliases: tuple[str, ...] = ()
    admin_only: bool = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        _open(ctx)
        if not args:
            raise CommandError(f"Try {self.usage}.")
        world = ctx.world
        # "/train Melee (Fencing) on Haske": names may be several words; "on" names who.
        thing, _, who = " ".join(args).partition(" on ")
        sheet = member(world, who.split() if who else [])
        if self.name == "learn":
            options = [
                (a, world.registry.get(Ability, a).name) for a in learnable(sheet, world.registry)
            ]
            staged = Staged.of({}, {}, [_pick(thing, options, "ability to learn")])
        elif self.name == "raise":
            options = [(a.value, a.value.title()) for a in Attribute]
            staged = Staged.of({_pick(thing, options, "attribute"): 1}, {}, [])
        else:
            options = [(s.id, s.name) for s in world.registry.all_of(Skill)]
            staged = Staged.of({}, {_pick(thing, options, "skill"): 1}, [])
        async with ctx.uow_factory() as uow:
            await uow.lock_game(world.game.id)
            fresh = await world_in(uow, world.game.id, world.game.owner_id)
            current = next(s for s in fresh.party if s.id == sheet.id)
            try:
                blocks = await _save(uow, fresh, current, staged, ctx.clock)
            except LevelUpError as e:
                raise CommandError(str(e)) from None
            await uow.commit()
        return [story_block(b) for b in blocks]


def levelling_commands() -> list[SpendCommand | LevelUpCommand | CampCommand]:
    return [
        LevelUpCommand(),
        SpendCommand("raise", "/raise <attribute> [on who]", "spend an attribute point now"),
        SpendCommand("train", "/train <skill> [on who]", "spend a skill point now"),
        SpendCommand("learn", "/learn <ability> [on who]", "learn an ability now"),
        CampCommand(),
    ]
