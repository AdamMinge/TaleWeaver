"""TaleWeaver-only fight replays (with coin). UPDATE_GOLDEN=1 rewrites the file."""

import os
from pathlib import Path

from parity.scenarios import SEP, fight, fixture_scenarios, render
from taleweaver_engine.packs import load_pack
from taleweaver_server.adapters.packs.files import BUILTIN_PACKS_DIR, read_pack_dir

GOLDEN = Path(__file__).parent / "golden" / "fights.txt"


def test_golden_fights_are_unchanged() -> None:
    files = read_pack_dir(BUILTIN_PACKS_DIR / "warhammer_fantasy")
    registry = load_pack("warhammer_fantasy", {"warhammer_fantasy": files}).registry
    text = (
        SEP.join(
            s.header + "\n" + render(fight(registry, s), with_coins=True)
            for s in fixture_scenarios()
        )
        + "\n"
    )
    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.write_text(text, encoding="utf-8")
    assert GOLDEN.read_text(encoding="utf-8") == text
