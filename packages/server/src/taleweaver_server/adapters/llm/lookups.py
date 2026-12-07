"""What both provider adapters do with a lookup the model asks for, and with its final
structured reply; each adapter only wraps the outcome in its own wire shape."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from taleweaver_server.domain.llm import LLMError, LookupTool

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LookupOutcome:
    text: str
    is_error: bool


async def run_lookup(
    by_name: Mapping[str, LookupTool[Any]], name: str, raw: str | Mapping[str, Any]
) -> LookupOutcome:
    """Run the named tool on the model's input (a JSON string or an object); every
    failure goes back to the model as a short error, never as an exception."""
    tool = by_name.get(name)
    if tool is None:
        return LookupOutcome(f"no tool named {name}", True)
    try:
        if isinstance(raw, str):
            arg = tool.input_model.model_validate_json(raw)
        else:
            arg = tool.input_model.model_validate(raw)
    except ValidationError:
        return LookupOutcome("the input didn't match the tool's schema", True)
    try:
        return LookupOutcome(await tool.run(arg), False)
    except Exception:
        log.exception("lookup tool %s failed", tool.name)
        return LookupOutcome("the lookup failed", True)


def parse_reply[T: BaseModel](schema: type[T], text: str) -> T:
    try:
        return schema.model_validate_json(text)
    except ValidationError:
        raise LLMError("the structured reply didn't match its schema") from None
