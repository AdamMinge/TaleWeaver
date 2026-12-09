"""The models the server offers: its own two, the priced models of the providers set up,
and whatever the local model server has pulled. The admin picks from these (the settings
page, a game's page, `/model`), and nothing else is saved: a new cloud model is offered
once an admin gives it a price, a new local one once it is pulled."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass

from taleweaver_server.application.settings import LiveSettings
from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.llm import LOCAL_PREFIX, local_name, provider_named_by

log = logging.getLogger(__name__)

LIST_TIMEOUT = 3.0  # seconds: the admin's page shouldn't wait on a sleeping GPU box
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
GROUPS = (("anthropic", "Anthropic"), ("openai", "OpenAI"), ("local", "Local"))
OTHER = "Other"


@dataclass(frozen=True)
class ModelGroup:
    label: str
    models: tuple[str, ...]


def check_model(model: str, providers: frozenset[str]) -> None:
    """A model id the server can call: its provider (if its name says one) is set up."""
    if not MODEL_ID.fullmatch(model):
        raise DomainError(f"{model[:40]!r} isn't a model id.")
    named = provider_named_by(model)
    if named == "local" and not local_name(model):
        raise DomainError(
            f"{LOCAL_PREFIX} names no model: write {LOCAL_PREFIX}<name>, "
            f"such as {LOCAL_PREFIX}qwen3:8b."
        )
    if named is None or named in providers:
        return
    if named == "local":
        raise DomainError(
            f"{model} is a {named} model, but no {named} model server is set up "
            "(TALEWEAVER_LOCAL_URL)."
        )
    raise DomainError(f"{model} is an {named} model, but this server has no {named} key.")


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
        except Exception as e:  # away, slow or refusing: the last list is good enough
            log.warning("listing the local models failed (%s): keeping the last list", e)
        return self._local

    def known(self) -> list[str]:
        """Every model offered: the server's own first, then by provider."""
        snapshot = self._live.snapshot
        priced = sorted(m for m in snapshot.prices if provider_named_by(m) in self.providers)
        own = [*snapshot.models, *self._live.defaults.models]
        return list(dict.fromkeys([*own, *priced, *self._local]))

    def groups(self) -> list[ModelGroup]:
        """The offered models by provider, for a select's option groups."""
        by_provider: dict[str, list[str]] = {}
        for model in self.known():
            by_provider.setdefault(provider_named_by(model) or OTHER, []).append(model)
        labels = [*GROUPS, (OTHER, OTHER)]
        return [
            ModelGroup(label, tuple(by_provider[key]))
            for key, label in labels
            if key in by_provider
        ]

    async def check(self, model: str, keep: Collection[str] = ()) -> None:
        """Refuse a model the server can't call or doesn't offer; one in `keep` (what is
        saved now) stays allowed even if it's no longer offered."""
        check_model(model, self.providers)
        if model in keep or model in self.known():
            return
        if provider_named_by(model) == "local":
            if model in [*await self.refresh()]:  # pulled a moment ago
                return
            raise DomainError(
                f"{model} isn't on the local model server: pull it first "
                f"(ollama pull {local_name(model)})."
            )
        raise DomainError(
            f"{model} has no price on this server: add it under Settings → Prices to offer it."
        )
