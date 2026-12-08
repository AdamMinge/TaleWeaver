"""The models an admin is offered for a game: the server's own, the priced models of the
providers set up, and whatever the local model server has pulled. A suggestion list only:
the checks (`check_model`) decide what may be saved."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from taleweaver_server.application.settings import LiveSettings
from taleweaver_server.domain.llm import provider_named_by

log = logging.getLogger(__name__)

LIST_TIMEOUT = 3.0  # seconds: the admin's page shouldn't wait on a sleeping GPU box


class ModelChoices:
    def __init__(
        self,
        live: LiveSettings,
        providers: frozenset[str],
        lister: Callable[[], Awaitable[list[str]]] | None,
    ) -> None:
        self._live, self.providers, self._lister = live, providers, lister
        self._local: list[str] = []

    async def refresh(self) -> list[str]:
        """Ask the local server for its models; on failure the last good list stands."""
        if self._lister is None:
            return self._local
        try:
            self._local = list(await asyncio.wait_for(self._lister(), LIST_TIMEOUT))
        except Exception:  # away, slow or refusing: suggestions aren't worth an error page
            log.warning("listing the local models failed: keeping the last list", exc_info=True)
        return self._local

    def known(self) -> list[str]:
        snapshot = self._live.snapshot
        priced = sorted(m for m in snapshot.prices if provider_named_by(m) in self.providers)
        return list(dict.fromkeys([*snapshot.models, *priced, *self._local]))
