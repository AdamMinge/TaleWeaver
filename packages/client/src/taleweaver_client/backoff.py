"""How long to wait between reconnects: the steps, then the last one forever."""

import itertools
from collections.abc import Iterable, Iterator

DEFAULT_BACKOFF = (1.0, 2.0, 5.0, 10.0)  # then every 10 s


def schedule(backoff: Iterable[float]) -> Iterator[float]:
    steps = list(backoff) or [10.0]
    return itertools.chain(steps, itertools.repeat(steps[-1]))
