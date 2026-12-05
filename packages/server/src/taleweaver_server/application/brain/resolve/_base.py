"""The resolver's shared shapes: what a resolver returns, the registry, the limits."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from taleweaver_engine.checks import Outcome

from taleweaver_server.domain.models import NewBlock
from taleweaver_server.domain.plan import (
    OpResult,
)

from ..state import TurnState

MAX_PARTY = 4


MAX_FOES = 6


MAX_WARES = 12


MAX_COUNT = 20


MAX_PASS_HOURS = 72


MAX_REST_HOURS = 24


HOURS_PER_DAY = 24


class OpRejectedError(Exception):
    """An operation that can't happen; the message is a short sentence for the GM."""


@dataclass(frozen=True)
class Applied:
    summary: str  # for the narrator (may name secrets)
    lines: tuple[NewBlock, ...] = ()  # for the player (never names secrets)
    outcome: Outcome | None = None


@dataclass(frozen=True)
class Resolution:
    results: tuple[OpResult, ...]
    lines: tuple[NewBlock, ...]
    errors: tuple[str, ...]  # "op {index} ({op}): {message}" per dropped operation
    outcomes: dict[str, Outcome]  # every check's outcome so far, by label


Resolver = Callable[[Any, TurnState], Applied]


_RESOLVERS: dict[type, Resolver] = {}


def resolves[T](op_type: type[T]) -> Callable[[Callable[[T, TurnState], Applied]], Resolver]:
    def register(fn: Callable[[T, TurnState], Applied]) -> Resolver:
        _RESOLVERS[op_type] = fn
        return fn

    return register


def registered() -> frozenset[type]:
    """The operations with a resolver (every one the model may send)."""
    return frozenset(_RESOLVERS)
