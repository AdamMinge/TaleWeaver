"""The GM bench: plays fixed scenarios with real (or replayed) models and prints a table
per scenario and model: turns that played, turns that failed, model calls, tokens, cost
(from the server's price table) and seconds.

    uv run python tools/bench.py --provider replay --replay-script script.json
    uv run python tools/bench.py --provider anthropic --yes-spend \\
        --models claude-opus-5-5,claude-haiku-5-5 --models claude-sonnet-5-5,claude-haiku-5-5

A cloud provider costs money: it needs --yes-spend, and its key exported in your own shell
(TALEWEAVER_ANTHROPIC_API_KEY or TALEWEAVER_OPENAI_API_KEY). A local model is free: export
TALEWEAVER_LOCAL_URL and name the models (--provider local --models local/qwen3:8b). The
bench runs on the test suite's in-memory store: nothing is written to a database. See
docs/bench.md."""

import argparse
import asyncio
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packages" / "server" / "tests"))  # the in-memory store

# the test suite's helpers aren't type-checked (mypy reads src and tools only)
from builders import user  # type: ignore[import-not-found]  # noqa: E402
from fakes import MemoryStore, memory_uow_factory  # type: ignore[import-not-found]  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from taleweaver_protocol import ServerMessage  # noqa: E402
from taleweaver_server.adapters.packs.files import BUILTIN_PACKS_DIR, read_pack_dir  # noqa: E402
from taleweaver_server.application.brain.game_master import GameMaster  # noqa: E402
from taleweaver_server.application.games import CreateGame, NewGame  # noqa: E402
from taleweaver_server.application.metering import PRICES, CheckSpend  # noqa: E402
from taleweaver_server.application.packs import PublishPackVersion  # noqa: E402
from taleweaver_server.application.settings import Defaults, LiveSettings  # noqa: E402
from taleweaver_server.config import SettingsError, load_settings  # noqa: E402
from taleweaver_server.domain.errors import DomainError  # noqa: E402
from taleweaver_server.domain.llm import (  # noqa: E402
    LLMClient,
    LLMError,
    LookupTool,
    ModelCall,
    Prompt,
    Streamed,
    Structured,
)
from taleweaver_server.entrypoints.bootstrap import utc_now  # noqa: E402
from taleweaver_server.entrypoints.wiring import (  # noqa: E402
    DEFAULT_MODELS,
    build_llm,
    model_access,
)

SCENARIOS = Path(__file__).resolve().parent / "bench_scenarios"
SPEND = "--yes-spend"
SEED = 2026  # the same dice for every model: the replies differ, not the luck
NO_LIMIT = Decimal(1000)  # the bench's own spend limit: the flag is the real guard
HEADER = (
    "| Scenario | Model | Turns ok | Failed | Calls | Tokens in | Tokens out | Cost | Seconds |"
)


@dataclass(frozen=True)
class Scenario:
    name: str
    pack: str
    archetype: str
    hero: str
    title: str
    premise: str
    actions: tuple[str, ...]


def load_scenarios(folder: Path) -> list[Scenario]:
    scenarios = []
    for path in sorted(folder.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        scenarios.append(Scenario(**(data | {"actions": tuple(data["actions"])})))
    return scenarios


@dataclass
class Row:
    scenario: str
    models: tuple[str, str]
    ok: int = 0
    failed: int = 0
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: Decimal = Decimal(0)
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)

    def line(self) -> str:
        return (
            f"| {self.scenario} | {self.models[0]} / {self.models[1]} | {self.ok} | {self.failed}"
            f" | {self.calls} | {self.tokens_in} | {self.tokens_out} | ${self.cost:.4f}"
            f" | {self.seconds:.1f} |"
        )


class Counted:
    """Counts the calls a provider is asked for (retries inside the adapter are its own)."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner, self.provider, self.calls = inner, inner.provider, 0

    async def structured[T: BaseModel](
        self,
        call: ModelCall,
        prompt: Prompt,
        schema: type[T],
        tools: Sequence[LookupTool[Any]] = (),
    ) -> Structured[T]:
        self.calls += 1
        return await self.inner.structured(call, prompt, schema, tools)

    async def stream_text(
        self, call: ModelCall, prompt: Prompt, on_text: Callable[[str], Awaitable[None]]
    ) -> Streamed:
        self.calls += 1
        return await self.inner.stream_text(call, prompt, on_text)


class Quiet:
    """The bench doesn't show the story: only whether each turn played."""

    async def chunk(self, text: str) -> None:
        pass

    async def send(self, message: ServerMessage) -> None:
        pass


async def run_one(scenario: Scenario, models: tuple[str, str], provider: LLMClient) -> Row:
    """One scenario with one pair of models, on a fresh in-memory server."""
    store = MemoryStore()
    factory, clock = memory_uow_factory(store), utc_now
    live = LiveSettings(factory, Defaults(models, PRICES, NO_LIMIT, NO_LIMIT, 8, 20))
    owner = user("bench")
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    await PublishPackVersion(factory, clock).execute(
        read_pack_dir(BUILTIN_PACKS_DIR / scenario.pack), builtin=True
    )
    game_id = await CreateGame(factory, clock, lambda: SEED).execute(
        NewGame(
            owner_id=owner.id,
            pack_id=scenario.pack,
            archetype_id=scenario.archetype,
            hero_name=scenario.hero,
            title=scenario.title,
            premise=scenario.premise,
        )
    )
    counted = Counted(provider)
    gm = GameMaster(
        factory,
        model_access(counted, factory, clock, live, CheckSpend(factory, clock, live)),
        clock,
    )
    row = Row(scenario.name, models)
    started = time.monotonic()

    async def play(action: str | None) -> None:
        if action is None:
            await gm.opening(game_id, owner.id, Quiet())
        else:
            await gm.take_turn(game_id, owner.id, action, Quiet())

    for turn in (None, *scenario.actions):  # the opening, then each action
        try:
            await play(turn)
            row.ok += 1
        except (LLMError, DomainError) as e:
            row.failed += 1
            row.errors.append(f"{type(e).__name__}: {e}")
    row.seconds = time.monotonic() - started
    row.calls = counted.calls
    for record in store.data.usage.values():
        row.tokens_in += record.usage.input_tokens + record.usage.cache_read_tokens
        row.tokens_in += record.usage.cache_write_tokens
        row.tokens_out += record.usage.output_tokens
        row.cost += record.cost_usd
    return row


def parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="bench", description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--provider", choices=("anthropic", "openai", "local", "replay"), required=True
    )
    parser.add_argument("--replay-script", default="", help="replay: the JSON file of replies")
    parser.add_argument(
        "--models",
        action="append",
        default=[],
        metavar="MAIN,CHEAP",
        help="a pair of models to bench (repeat to compare); default: the provider's",
    )
    parser.add_argument("--scenarios", default=str(SCENARIOS), help="a folder of *.yaml")
    parser.add_argument(SPEND, action="store_true", help="a cloud provider costs money")
    return parser.parse_args(argv)


FREE = frozenset({"replay", "local"})


def provider_for(args: argparse.Namespace) -> LLMClient | None:
    """The provider the server itself would build; keys and the local URL only from the
    environment."""
    named: dict[str, str] = {}
    if args.provider == "local":  # the server refuses a local default without its models
        named = dict(zip(("main_model", "cheap_model"), model_pairs(args)[0], strict=True))
    settings = load_settings(
        _env_file=None,  # never the repo's .env: a real key is exported by the owner
        database_url="postgresql+asyncpg://bench@localhost/unused",
        token_secret="bench-only-not-a-secret-0123456789abcdef",
        llm_provider=args.provider,
        replay_script=args.replay_script,
        **named,
    )
    return build_llm(settings)


def model_pairs(args: argparse.Namespace) -> list[tuple[str, str]]:
    pairs = []
    for text in args.models or [
        ",".join(DEFAULT_MODELS.get(args.provider, DEFAULT_MODELS["anthropic"]))
    ]:
        main, _, cheap = text.partition(",")
        pairs.append((main.strip(), (cheap or main).strip()))
    return pairs


async def bench(args: argparse.Namespace, provider: LLMClient) -> list[Row]:
    rows = []
    for scenario in load_scenarios(Path(args.scenarios)):
        for models in model_pairs(args):
            rows.append(await run_one(scenario, models, provider))
    return rows


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    if args.provider not in FREE and not args.yes_spend:
        print(f"bench: {args.provider} costs money; add {SPEND} to run it.", file=sys.stderr)
        return 2
    try:
        provider = provider_for(args)
    except SettingsError as e:
        print(f"bench: {e}", file=sys.stderr)
        return 2
    if provider is None:
        missing = "TALEWEAVER_LOCAL_URL" if args.provider == "local" else "key"
        print(f"bench: no {args.provider} {missing} in the environment.", file=sys.stderr)
        return 2
    rows = asyncio.run(bench(args, provider))
    print(HEADER)
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for row in rows:
        print(row.line())
    for row in rows:
        for error in row.errors:
            print(f"- {row.scenario} ({row.models[0]}): {error}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
