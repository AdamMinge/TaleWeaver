"""The replay provider: scripted replies from a file, for the smoke test and the bench."""

import json
from pathlib import Path

import pytest
from pydantic import BaseModel
from taleweaver_server.adapters.llm.replay import ReplayLLM
from taleweaver_server.config import SettingsError, load_settings
from taleweaver_server.domain.llm import (
    ChatMessage,
    LLMUnavailableError,
    ModelCall,
    Prompt,
    SystemBlock,
)

CALL = ModelCall(role="decide", model="m", effort="low", max_tokens=100)
PROMPT = Prompt(system=(SystemBlock("rules"),), messages=(ChatMessage("user", "hi"),))


class Answer(BaseModel):
    ok: bool


def script(tmp_path: Path, replies: list[object]) -> ReplayLLM:
    path = tmp_path / "script.json"
    path.write_text(json.dumps(replies))
    return ReplayLLM.from_file(str(path))


async def test_replay_replies_in_order_and_bills_nothing(tmp_path: Path) -> None:
    llm = script(tmp_path, [{"ok": True}, "Rain falls on Wendt."])
    first = await llm.structured(CALL, PROMPT, Answer)
    assert first.value == Answer(ok=True) and first.billed == () and first.model == "m"
    chunks: list[str] = []

    async def on_text(text: str) -> None:
        chunks.append(text)

    second = await llm.stream_text(CALL, PROMPT, on_text)
    assert second.text == "Rain falls on Wendt." and "".join(chunks) == second.text
    assert len(chunks) > 1 and second.billed == ()


async def test_replay_runs_out_with_a_provider_error(tmp_path: Path) -> None:
    llm = script(tmp_path, [{"ok": True}])
    await llm.structured(CALL, PROMPT, Answer)
    with pytest.raises(LLMUnavailableError):
        await llm.structured(CALL, PROMPT, Answer)


async def test_a_reply_of_the_wrong_kind_is_a_provider_error(tmp_path: Path) -> None:
    llm = script(tmp_path, ["prose, not an object"])
    with pytest.raises(LLMUnavailableError):
        await llm.structured(CALL, PROMPT, Answer)


def test_replay_is_refused_in_prod_and_needs_a_script(tmp_path: Path) -> None:
    base = {"database_url": "postgresql+asyncpg://u@h/d", "_env_file": None}
    strong = {"token_secret": "t" * 40, "admin_password": "a-strong-admin-pw"}
    with pytest.raises(SettingsError, match="replay"):
        load_settings(
            **base, **strong, environment="prod", llm_provider="replay", replay_script="/x.json"
        )
    with pytest.raises(SettingsError, match="replay_script"):
        load_settings(**base, token_secret="t" * 40, llm_provider="replay")
    ok = load_settings(
        **base, token_secret="t" * 40, llm_provider="replay", replay_script=str(tmp_path / "s.json")
    )
    assert ok.llm_provider == "replay"
