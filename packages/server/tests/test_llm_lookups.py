"""The lookup-tool runner both provider adapters share."""

import logging

import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.lookups import LookupOutcome, parse_reply, run_lookup
from taleweaver_server.domain.llm import LLMError, LookupTool


class Where(BaseModel):
    name: str


async def find(arg: BaseModel) -> str:
    assert isinstance(arg, Where)
    return f"{arg.name} is by the river"


async def broken(arg: BaseModel) -> str:
    raise RuntimeError("database gone")


TOOLS = {
    "find": LookupTool("find", "find a place", Where, find),
    "broken": LookupTool("broken", "always fails", Where, broken),
}


async def test_unknown_tool() -> None:
    assert await run_lookup(TOOLS, "nope", {}) == LookupOutcome("no tool named nope", True)


async def test_input_that_doesnt_fit() -> None:
    wrong = LookupOutcome("the input didn't match the tool's schema", True)
    assert await run_lookup(TOOLS, "find", '{"place": 3}') == wrong
    assert await run_lookup(TOOLS, "find", "not json") == wrong
    assert await run_lookup(TOOLS, "find", {"name": 3}) == wrong


async def test_a_failing_tool_is_logged_and_hidden(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        outcome = await run_lookup(TOOLS, "broken", {"name": "Wendt"})
    assert outcome == LookupOutcome("the lookup failed", True)
    assert "lookup tool broken failed" in caplog.text and "database gone" in caplog.text


async def test_a_good_lookup() -> None:
    assert await run_lookup(TOOLS, "find", {"name": "Wendt"}) == LookupOutcome(
        "Wendt is by the river", False
    )
    assert (await run_lookup(TOOLS, "find", '{"name": "Wendt"}')).text == "Wendt is by the river"


def test_parse_reply_raises_llm_error() -> None:
    assert parse_reply(Where, '{"name": "Wendt"}') == Where(name="Wendt")
    with pytest.raises(LLMError, match="didn't match its schema"):
        parse_reply(Where, '{"name": 3}')
