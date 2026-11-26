"""The model port: what the brain needs from a language model, in provider-neutral terms.

Adapters (Anthropic now, OpenAI later) implement `LLMClient`; nothing outside them imports
a provider SDK. Errors carry a sentence that is safe to show the player.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel

Effort = Literal["low", "medium", "high", "xhigh", "max"]
GENERIC_TROUBLE = "The game master is having trouble — please try again."


@dataclass(frozen=True)
class SystemBlock:
    text: str
    cache: bool = False  # stable text the provider may cache (keep it byte-identical)


@dataclass(frozen=True)
class ChatMessage:
    role: Literal["user", "assistant"]
    text: str


@dataclass(frozen=True)
class Prompt:
    system: tuple[SystemBlock, ...]
    messages: tuple[ChatMessage, ...]


@dataclass(frozen=True)
class ModelCall:
    role: str  # which brain role makes the call ("decide", "narrate", "memory"), for metering
    model: str
    effort: Effort
    max_tokens: int


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "LLMUsage") -> "LLMUsage":
        return LLMUsage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )


ZERO_USAGE = LLMUsage(0, 0)


@dataclass(frozen=True)
class Structured[T]:
    value: T
    usage: LLMUsage
    model: str  # the model that answered (a server-side fallback may differ from the request)


@dataclass(frozen=True)
class Streamed:
    text: str
    usage: LLMUsage
    model: str


@dataclass(frozen=True)
class LookupTool:
    """A read-only tool the model may call while preparing a structured reply."""

    name: str
    description: str
    input_model: type[BaseModel]
    run: Callable[[BaseModel], Awaitable[str]]


class LLMError(Exception):
    """A model call failed; `player_message` is safe to show, `retryable` says if trying
    again may help."""

    retryable = False

    def __init__(self, detail: str = "", *, player_message: str = GENERIC_TROUBLE) -> None:
        super().__init__(detail or player_message)
        self.player_message = player_message


class LLMRefusalError(LLMError):
    def __init__(self, category: str | None = None) -> None:
        super().__init__(
            f"refused ({category or 'unspecified'})",
            player_message="The game master won't narrate that. Try a different approach.",
        )
        self.category = category


class LLMCutOffError(LLMError):
    def __init__(self) -> None:
        super().__init__("the reply hit max_tokens")


class LLMUnavailableError(LLMError):
    retryable = True

    def __init__(self, detail: str = "") -> None:
        super().__init__(
            detail or "provider unavailable",
            player_message="The game master can't be reached right now — please try again shortly.",
        )


class LLMClient(Protocol):
    provider: str

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool] = (),
    ) -> Structured[T]: ...

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed: ...
