"""TaleWeaver's combat replays InfinityRoll's recorded fights roll for roll."""

import pytest
from parity.scenarios import fight, fixture_blocks, fixture_scenarios, render
from taleweaver_engine.packs import load_pack
from taleweaver_engine.registry import Registry
from taleweaver_server.adapters.packs.files import BUILTIN_PACKS_DIR, read_pack_dir


@pytest.fixture(scope="module")
def warhammer() -> Registry:
    files = read_pack_dir(BUILTIN_PACKS_DIR / "warhammer_fantasy")
    return load_pack("warhammer_fantasy", {"warhammer_fantasy": files}).registry


def first_difference(want: str, got: str) -> str:
    for i, (a, b) in enumerate(zip(want.splitlines(), got.splitlines(), strict=False)):
        if a != b:
            return f"line {i}:\n  infinityroll: {a}\n  taleweaver:   {b}"
    return "different lengths"


def test_fights_match_infinityroll_roll_for_roll(warhammer: Registry) -> None:
    for scenario, block in zip(fixture_scenarios(), fixture_blocks(), strict=True):
        got = scenario.header + "\n" + render(fight(warhammer, scenario))
        assert got == block, f"{scenario.header}\n{first_difference(block, got)}"
