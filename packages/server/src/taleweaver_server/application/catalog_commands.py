"""The command catalogue: every command the player may use, and the values that fit its
argument now — what the web client's command suggestions are made from. Nothing secret: only
what /help, /party, /codex and the screens already show."""

from collections.abc import Sequence
from typing import Protocol

from taleweaver_engine.content import Ability, Skill
from taleweaver_engine.progression import learnable
from taleweaver_engine.stats import Attribute
from taleweaver_protocol import ArgChoice, CatalogEntry, CommandCatalog

from taleweaver_server.domain.models import User

from .command_base import Command
from .games import GameWorld
from .knowledge import known
from .levelup import ability_note
from .trade import merchants_here

MEMBER_COMMANDS = frozenset({"sheet", "stats", "skills", "abilities", "worn", "gear", "levelup"})
SPEND_COMMANDS = frozenset({"raise", "train", "learn"})  # "/train Melee on Odo"
KNOWN_COMMANDS = frozenset({"codex", "look"})
EXTRA = (  # answered by the registry or the GM, not by a command object
    CatalogEntry(name="help", usage="/help", help="this list"),
    CatalogEntry(name="retry", usage="/retry", help="tell the last turn again, in new words"),
    CatalogEntry(
        name="fate",
        usage="/fate <what>",
        help="spend a point of luck to make a small thing true",
    ),
)


class Listing(Protocol):
    def commands_for(self, user: User) -> Sequence[Command]: ...


def _choices(world: GameWorld) -> dict[str, list[ArgChoice]]:
    hero = world.party[0]
    members = [ArgChoice(value=s.name, note=f"L{s.level}") for s in world.party]
    choices = dict.fromkeys(MEMBER_COMMANDS, members)
    choices["shop"] = [
        ArgChoice(value=e.name, note=e.attitude.value if e.attitude else "")
        for e in merchants_here(world)
    ]
    choices["raise"] = [
        ArgChoice(value=a.value.title(), note=str(hero.attributes.get(a))) for a in Attribute
    ]
    choices["train"] = [
        ArgChoice(value=s.name, note=f"rank {hero.skills.get(s.id, 0)}")
        for s in world.registry.all_of(Skill)
    ]
    abilities = [world.registry.get(Ability, a) for a in learnable(hero, world.registry)]
    choices["learn"] = [ArgChoice(value=a.name, note=ability_note(a)) for a in abilities]
    told = [ArgChoice(value=e.name, note=e.kind.value) for e in known(world)]
    for name in KNOWN_COMMANDS:
        choices[name] = told
    return choices


def _suggested(command: Command) -> list[ArgChoice]:
    """A command that knows its own suggestions (such as /model's models) gives them."""
    suggestions = getattr(command, "suggestions", None)
    return list(suggestions()) if callable(suggestions) else []


def command_catalog(world: GameWorld, user: User, registry: Listing) -> CommandCatalog:
    choices = _choices(world)
    entries = [
        CatalogEntry(
            name=c.name,
            aliases=[],  # one name per command; the field stays for 1.8 readers
            usage=c.usage,
            help=c.help,
            choices=choices.get(c.name) or _suggested(c),
            on_who=c.name in SPEND_COMMANDS,
        )
        for c in registry.commands_for(user)
    ]
    return CommandCatalog(commands=[*entries, *EXTRA], members=[s.name for s in world.party])
