"""The GM bench runs offline with the replay provider, and never spends without a flag."""

import json
from pathlib import Path

import bench
import pytest
from brain_builders import plan

pytestmark = pytest.mark.slow  # it loads the built-in Warhammer pack per scenario


def replay_script(tmp_path: Path) -> Path:
    replies: list[object] = []
    for scenario in bench.load_scenarios(bench.SCENARIOS):
        for _ in range(1 + len(scenario.actions)):  # the opening, then each action
            replies += [plan().model_dump(mode="json"), "The story goes on."]
    path = tmp_path / "script.json"
    path.write_text(json.dumps(replies))
    return path


def test_the_bench_runs_offline_with_replay(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = bench.main(["--provider", "replay", "--replay-script", str(replay_script(tmp_path))])
    out = capsys.readouterr().out
    assert code == 0, out
    for scenario in bench.load_scenarios(bench.SCENARIOS):
        assert f"| {scenario.name} |" in out
    assert (
        "| Scenario | Model | Turns ok | Failed | Calls | Tokens in | Tokens out | Cost | Seconds |"
        in out
    )
    assert "$0.0000" in out


def test_the_bench_refuses_to_spend_without_a_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert bench.main(["--provider", "anthropic"]) == 2
    assert "--yes-spend" in capsys.readouterr().err


def test_a_local_model_costs_nothing_so_needs_no_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from taleweaver_server.adapters.llm.router import RoutedLLM

    argv = ["--provider", "local", "--models", "local/a,local/b"]
    monkeypatch.delenv("TALEWEAVER_LOCAL_URL", raising=False)
    assert bench.main(argv) == 2  # no server to reach, but not a spending refusal
    err = capsys.readouterr().err
    assert "TALEWEAVER_LOCAL_URL" in err and "--yes-spend" not in err
    monkeypatch.setenv("TALEWEAVER_LOCAL_URL", "http://localhost:11434/v1")
    provider = bench.provider_for(bench.parse(argv))
    assert isinstance(provider, RoutedLLM) and set(provider.clients) == {"local"}
