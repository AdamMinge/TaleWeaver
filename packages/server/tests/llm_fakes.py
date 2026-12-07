"""A scripted stand-in for the model: tests decide exactly what it answers."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from pydantic import BaseModel
from taleweaver_server.domain.llm import (
    Billed,
    LLMError,
    LLMUsage,
    LookupTool,
    ModelCall,
    ModelUsage,
    Prompt,
    Streamed,
    Structured,
)

USAGE = LLMUsage(input_tokens=1000, output_tokens=200)


class ScriptedLLM:
    """Each call pops the next scripted reply.

    structured: a BaseModel or JSON string (the answer), an LLMError (raised), or a list of
    ("tool", name, input) steps followed by the answer.
    stream_text: a string (streamed in 3 chunks), an LLMError, or ("chunks", [...], error)
    to stream those chunks and then raise the error.
    """

    provider = "scripted"

    def __init__(
        self,
        replies: Sequence[Any],
        *,
        model: str = "scripted-model",
        billed: Billed | None = None,
    ) -> None:
        self.replies = list(replies)
        self.model = model
        self.billed = billed if billed is not None else (ModelUsage(model, USAGE),)
        self.calls: list[tuple[ModelCall, Prompt]] = []
        self.tool_outputs: list[str] = []

    def _next(self) -> Any:
        if not self.replies:
            raise AssertionError("ScriptedLLM ran out of replies")
        reply = self.replies.pop(0)
        if isinstance(reply, LLMError):
            raise reply
        return reply

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool[Any]] = (),
    ) -> Structured[T]:
        self.calls.append((call, prompt))
        reply = self._next()
        steps = reply if isinstance(reply, list) else [reply]
        by_name = {t.name: t for t in tools}
        for step in steps[:-1]:
            _, name, args = step
            tool = by_name[name]
            self.tool_outputs.append(await tool.run(tool.input_model.model_validate(args)))
        final = steps[-1]
        if isinstance(final, LLMError):
            raise final
        value = (
            schema.model_validate_json(final)
            if isinstance(final, str)
            else schema.model_validate(final.model_dump())
        )
        return Structured(value, self.billed, self.model)

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        self.calls.append((call, prompt))
        text = self._next()
        if isinstance(text, tuple):  # ("chunks", [...], error): stream some, then fail
            _, chunks, error = text
            for chunk in chunks:
                await on_text(chunk)
            raise error
        third = max(1, len(text) // 3)
        for chunk in (text[:third], text[third : 2 * third], text[2 * third :]):
            await on_text(chunk)
        return Streamed(text, self.billed, self.model)
