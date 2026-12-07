"""The replay provider: scripted replies read from a JSON file, in order — for the
end-to-end smoke test and the offline bench. Refused in production (see config).

The file holds a list: an object answers a structured call (validated against the
schema asked for), a string is streamed narration. It bills nothing."""

import json
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from taleweaver_server.domain.llm import (
    LLMUnavailableError,
    LookupTool,
    ModelCall,
    Prompt,
    Streamed,
    Structured,
)

CHUNKS = 4  # streamed narration arrives in this many pieces


class ReplayLLM:
    provider = "replay"

    def __init__(self, replies: Sequence[Any]) -> None:
        self._replies = list(replies)

    @classmethod
    def from_file(cls, path: str) -> "ReplayLLM":
        replies = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(replies, list):
            raise ValueError("a replay script is a JSON list of replies")
        return cls(replies)

    def _next(self, want: type) -> Any:
        if not self._replies:
            raise LLMUnavailableError("the replay script ran out")
        reply = self._replies.pop(0)
        if not isinstance(reply, want):
            raise LLMUnavailableError(f"the replay script has a {type(reply).__name__} here")
        return reply

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool[Any]] = (),
    ) -> Structured[T]:
        reply = self._next(dict)
        try:
            value = schema.model_validate(reply)
        except ValidationError as e:
            raise LLMUnavailableError(f"the replay reply doesn't fit {schema.__name__}") from e
        return Structured(value, (), call.model)

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        text: str = self._next(str)
        size = max(1, -(-len(text) // CHUNKS))
        for start in range(0, len(text), size):
            await on_text(text[start : start + size])
        return Streamed(text, (), call.model)
