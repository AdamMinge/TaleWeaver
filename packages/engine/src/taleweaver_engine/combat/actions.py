"""What a combatant can do on its turn."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AttackAction:
    target: str


@dataclass(frozen=True)
class AbilityAction:
    ability: str
    targets: tuple[str, ...]


@dataclass(frozen=True)
class ItemAction:
    item: str
    targets: tuple[str, ...]


@dataclass(frozen=True)
class DefendAction:
    pass


@dataclass(frozen=True)
class FleeAction:
    pass


Action = AttackAction | AbilityAction | ItemAction | DefendAction | FleeAction


class IllegalActionError(Exception):
    """The action isn't one of the actor's legal actions right now."""
