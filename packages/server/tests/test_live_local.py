"""Opt-in smoke test against a model on your own server (costs nothing).

Start one (for example `docker compose -f deploy/compose.yml --profile local up -d ollama`
and `docker compose -f deploy/compose.yml exec ollama ollama pull qwen3:4b`), then:
TALEWEAVER_LIVE_LOCAL=1 TALEWEAVER_LOCAL_URL=http://localhost:11434/v1 \\
TALEWEAVER_LOCAL_MODEL=local/qwen3:4b uv run pytest -m live packages/server/tests/test_live_local.py
"""

import os

import openai
import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.local import LocalLLM
from taleweaver_server.domain.llm import ChatMessage, LookupTool, ModelCall, Prompt, SystemBlock
from taleweaver_server.domain.plan import TurnPlan

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("TALEWEAVER_LIVE_LOCAL") != "1", reason="live test not enabled"
    ),
]


# read while collecting: the suite's isolated_env fixture removes TALEWEAVER_* before a test
URL = os.environ.get("TALEWEAVER_LOCAL_URL", "")
MODEL = os.environ.get("TALEWEAVER_LOCAL_MODEL", "local/qwen3:4b")
REASONING = os.environ.get("TALEWEAVER_LOCAL_REASONING", "")


def call() -> ModelCall:
    return ModelCall(role="smoke", model=MODEL, effort="low", max_tokens=3000)


class Weather(BaseModel):
    sky: str
    raining: bool


class Find(BaseModel):
    query: str


def llm() -> LocalLLM:
    client = openai.AsyncOpenAI(api_key="local", base_url=URL, timeout=600)
    return LocalLLM(client, reasoning_effort=REASONING)


def prompt(text: str) -> Prompt:
    return Prompt((SystemBlock("Answer briefly."),), (ChatMessage("user", text),))


async def test_live_models_structured_stream_and_turn_plan() -> None:
    assert call().model in await llm().models()
    weather = await llm().structured(call(), prompt("It is raining in Wendt."), Weather)
    assert isinstance(weather.value, Weather) and weather.usage.output_tokens > 0
    plan = await llm().structured(call(), prompt("Plan nothing: the player waits."), TurnPlan)
    assert isinstance(plan.value, TurnPlan)

    async def find(arg: BaseModel) -> str:
        assert isinstance(arg, Find)
        return "potion — Potion"

    tool = LookupTool("find_content", "Find content ids by words.", Find, find)
    found = await llm().structured(
        call(),
        prompt("Look up the id of a healing potion with find_content, then answer."),
        Weather,
        [tool],
    )
    assert isinstance(found.value, Weather)  # a small model may skip the lookup: that's fine
    chunks: list[str] = []

    async def on_text(t: str) -> None:
        chunks.append(t)

    told = await llm().stream_text(call(), prompt("Say hello in five words."), on_text)
    assert told.text == "".join(chunks) and told.text.strip() and "<think>" not in told.text
