"""The model port: what the brain needs from a language model, in provider-neutral terms.

Adapters (Anthropic now, OpenAI later) implement `LLMClient`; nothing outside them imports
a provider SDK. Errors carry a sentence that is safe to show the player.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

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
class ModelUsage:
    """Tokens one model was paid for: each model in a call is priced at its own rate."""

    model: str
    usage: LLMUsage


type Billed = tuple[ModelUsage, ...]


def merge_billed(entries: Sequence[ModelUsage]) -> Billed:
    """One entry per model, in first-seen order."""
    totals: dict[str, LLMUsage] = {}
    for entry in entries:
        totals[entry.model] = totals.get(entry.model, ZERO_USAGE) + entry.usage
    return tuple(ModelUsage(model, usage) for model, usage in totals.items())


def _total(billed: Billed) -> LLMUsage:
    return sum((entry.usage for entry in billed), ZERO_USAGE)


@dataclass(frozen=True)
class Structured[T]:
    value: T
    billed: Billed  # every attempt and round of the call, by model
    model: str  # the model that answered (a server-side fallback may differ from the request)

    @property
    def usage(self) -> LLMUsage:
        return _total(self.billed)


@dataclass(frozen=True)
class Streamed:
    text: str
    billed: Billed
    model: str

    @property
    def usage(self) -> LLMUsage:
        return _total(self.billed)


@dataclass(frozen=True)
class LookupTool[A: BaseModel]:
    """A read-only tool the model may call while preparing a structured reply; `run` gets
    the model's input already validated as `input_model`."""

    name: str
    description: str
    input_model: type[A]
    run: Callable[[A], Awaitable[str]]


class LLMError(Exception):
    """A model call failed; `player_message` is safe to show, `retryable` says if trying
    again may help."""

    retryable = False

    def __init__(self, detail: str = "", *, player_message: str = GENERIC_TROUBLE) -> None:
        super().__init__(detail or player_message)
        self.player_message = player_message
        self.billed: Billed = ()  # what the failed call was still charged for (adapters set it)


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
        tools: Sequence[LookupTool[Any]] = (),
    ) -> Structured[T]: ...

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed: ...


LOCAL_PREFIX = "local/"  # a local model: "local/qwen3:8b" is the local server's "qwen3:8b"

# Model ids each provider uses: a model named for the other provider would fail every call.
PROVIDER_PREFIXES: dict[str, tuple[str, ...]] = {
    "anthropic": ("claude-",),
    "openai": ("gpt-", "o1", "o3", "o4", "chatgpt"),
    "local": (LOCAL_PREFIX,),
}


def local_name(model: str) -> str:
    """The local server's own name for a `local/…` model."""
    return model.removeprefix(LOCAL_PREFIX)


def provider_named_by(model: str) -> str | None:
    """The provider whose ids look like `model`, if any."""
    for provider, prefixes in PROVIDER_PREFIXES.items():
        if model.startswith(prefixes):
            return provider
    return None
