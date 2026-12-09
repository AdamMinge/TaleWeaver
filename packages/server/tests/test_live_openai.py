"""Opt-in smoke test against the real OpenAI API (costs a fraction of a cent).

Export the key in your own shell, then:
TALEWEAVER_LIVE_OPENAI=1 uv run pytest -m live packages/server/tests/test_live_openai.py
"""

import os

import openai
import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.openai import OpenAILLM
from taleweaver_server.domain.llm import ChatMessage, LookupTool, ModelCall, Prompt, SystemBlock
from taleweaver_server.domain.plan import TurnPlan

# read while collecting: the suite's isolated_env fixture removes TALEWEAVER_* before a test
KEY = os.environ.get("TALEWEAVER_OPENAI_API_KEY", "")

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("TALEWEAVER_LIVE_OPENAI") != "1", reason="live test not enabled"
    ),
]

CALL = ModelCall(role="smoke", model="gpt-6-luna", effort="low", max_tokens=3000)


class Weather(BaseModel):
    sky: str
    raining: bool


class Find(BaseModel):
    query: str


def llm() -> OpenAILLM:
    return OpenAILLM(openai.AsyncOpenAI(api_key=KEY))


def prompt(text: str) -> Prompt:
    return Prompt((SystemBlock("Answer briefly."),), (ChatMessage("user", text),))


async def test_live_structured_stream_and_turn_plan() -> None:
    weather = await llm().structured(CALL, prompt("It is raining in Wendt."), Weather)
    assert isinstance(weather.value, Weather) and weather.usage.output_tokens > 0
    plan = await llm().structured(CALL, prompt("Plan nothing: the player waits."), TurnPlan)
    assert isinstance(plan.value, TurnPlan)
    looked: list[str] = []

    async def find(arg: BaseModel) -> str:
        assert isinstance(arg, Find)
        looked.append(arg.query)
        return "potion — Potion"

    tool = LookupTool("find_content", "Find content ids by words.", Find, find)
    found = await llm().structured(
        CALL,
        prompt("Look up the id of a healing potion with find_content, then answer."),
        Weather,
        [tool],
    )
    assert isinstance(found.value, Weather) and looked
    chunks: list[str] = []

    async def on_text(t: str) -> None:
        chunks.append(t)

    told = await llm().stream_text(CALL, prompt("Say hello in five words."), on_text)
    assert told.text == "".join(chunks) and told.usage.output_tokens > 0
