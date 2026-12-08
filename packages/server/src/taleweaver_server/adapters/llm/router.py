"""One `LLMClient` over every provider the server has set up: each call goes to the
provider its model's name belongs to (`claude-…`, `gpt-…`, `local/…`), and a name no
provider claims goes to the default. A model of a provider that isn't set up fails before
anything is sent."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel

from taleweaver_server.domain.llm import (
    LLMClient,
    LLMError,
    LookupTool,
    ModelCall,
    Prompt,
    Streamed,
    Structured,
    provider_named_by,
)


class RoutedLLM:
    def __init__(self, clients: Mapping[str, LLMClient], default: str) -> None:
        if default not in clients:
            raise ValueError(f"the default provider {default} has no client")
        self.provider = default
        self.clients: Mapping[str, LLMClient] = MappingProxyType(dict(clients))

    def _client(self, model: str) -> LLMClient:
        provider = provider_named_by(model) or self.provider
        client = self.clients.get(provider)
        if client is None:
            raise LLMError(f"{model} is a {provider} model, and {provider} isn't set up here")
        return client

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool[Any]] = (),
    ) -> Structured[T]:
        return await self._client(call.model).structured(call, prompt, schema, tools)

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        return await self._client(call.model).stream_text(call, prompt, on_text)
