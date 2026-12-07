"""A TaleWeaver server for the web client's browser journeys: in-memory storage, the
built-in packs, a scripted (replayed) game master, one admin, and pictures from a fake
image generator (a picture worker runs beside the server), serving web/dist.

    uv run python tests/web_e2e_server.py --port 8765

Playwright starts it (web/playwright.config.ts). The GM's replies are used in order, so the
journeys that talk to the GM run in a fixed order; test mode needs no GM at all.
"""

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "packages" / "server" / "tests")]

import uvicorn  # noqa: E402
from api_helpers import PASSWORD, MemoryApp, memory_app  # noqa: E402
from brain_builders import WENDT, foe, plan, start_combat  # noqa: E402
from fakes import FakeImageGenerator, memory_uow_factory  # noqa: E402
from taleweaver_server.adapters.llm.replay import ReplayLLM  # noqa: E402
from taleweaver_server.domain.models import UserRole  # noqa: E402
from taleweaver_server.entrypoints.bootstrap import (  # noqa: E402
    choose_default_pack,
    install_builtin_packs,
)
from taleweaver_server.entrypoints.wiring import build_worker  # noqa: E402

ADMIN = "mira"  # password: api_helpers.PASSWORD ("correct horse")
OPENING_TEXT = (
    "Rain hammers the slate roofs of Wendt as you step off the ferry. Lamps burn low in "
    "the windows of the Drowned Rat, and somewhere a dog will not stop barking.\n\n"
    "@Ferryman: Mind the third plank. It bites.\n\n"
    "[[suggestions]]\n- Head for the Drowned Rat\n- Ask the ferryman about the town\n"
)
TALK_TEXT = (
    "The ferryman spits into the river and studies you for a long moment.\n\n"
    "@Ferryman: Wolves have been taking sheep on the north road. Nobody goes there after "
    "dark.\n\n[[suggestions]]\n- Take the north road\n- Buy a lantern first\n"
)
TALK = {
    "op": "check",
    "label": "talk",
    "who": "hero",
    "attribute": "presence",
    "skill": "",
    "dc": "moderate",
    "reason": "a wary ferryman",
}


def replies() -> list[object]:
    """What the GM says, in the order the journeys ask (see web/e2e/journeys.spec.ts)."""
    return [
        plan(WENDT, {"op": "move_party", "place": "wendt"}).model_dump(mode="json"),
        OPENING_TEXT,
        plan(TALK).model_dump(mode="json"),
        TALK_TEXT,
        plan(start_combat(foe("wolf"))).model_dump(mode="json"),
        "A grey shape slinks out of the reeds, then another. Yellow eyes. Low growls.",
        "The last wolf limps into the dark. The north road is quiet again.",
    ]


async def build(web_dir: str) -> MemoryApp:
    m = memory_app(llm=ReplayLLM(replies()), images=FakeImageGenerator(), web_dir=web_dir)
    factory = memory_uow_factory(m.store)
    await install_builtin_packs(factory, m.clock)
    await choose_default_pack(factory, m.clock)
    await m.add_user(ADMIN, role=UserRole.ADMIN)
    return m


async def serve(m: MemoryApp, port: int) -> None:
    """The server, and beside it a worker making the pictures players ask for."""
    config = uvicorn.Config(m.app, host="127.0.0.1", port=port, log_level="warning")
    worker = build_worker(m.services, memory_uow_factory(m.store), {"picture"})

    async def make_pictures() -> None:
        while True:
            if not await worker.execute():
                await asyncio.sleep(0.2)

    pictures = asyncio.create_task(make_pictures())
    try:
        await uvicorn.Server(config).serve()
    finally:
        pictures.cancel()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--web-dir", default=str(ROOT / "web" / "dist"))
    args = parser.parse_args()
    print(f"e2e server for {ADMIN} / {PASSWORD} on http://127.0.0.1:{args.port}", flush=True)
    asyncio.run(_main(args.web_dir, args.port))


async def _main(web_dir: str, port: int) -> None:
    await serve(await build(web_dir), port)


if __name__ == "__main__":
    main()
