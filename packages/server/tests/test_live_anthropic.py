"""Opt-in smoke test against the real Anthropic API (costs a fraction of a cent).

TALEWEAVER_LIVE_ANTHROPIC=1 TALEWEAVER_ANTHROPIC_API_KEY=... uv run pytest -m live
"""

import os

import anthropic
import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.anthropic import AnthropicLLM
from taleweaver_server.domain.llm import ChatMessage, ModelCall, Prompt, SystemBlock

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("TALEWEAVER_LIVE_ANTHROPIC") != "1", reason="live test not enabled"
    ),
]

CALL = ModelCall(role="smoke", model="claude-haiku-5-5", effort="low", max_tokens=300)


class Weather(BaseModel):
    sky: str
    raining: bool


async def test_live_structured_and_stream() -> None:
    llm = AnthropicLLM(anthropic.AsyncAnthropic(api_key=os.environ["TALEWEAVER_ANTHROPIC_API_KEY"]))
    prompt = Prompt(
        system=(SystemBlock("Answer briefly.", cache=True),),
        messages=(ChatMessage("user", "It is raining in Wendt."),),
    )
    result = await llm.structured(CALL, prompt, Weather)
    assert isinstance(result.value, Weather) and result.usage.output_tokens > 0
    chunks: list[str] = []

    async def on_text(t: str) -> None:
        chunks.append(t)

    streamed = await llm.stream_text(CALL, prompt, on_text)
    assert streamed.text == "".join(chunks) and streamed.usage.output_tokens > 0
