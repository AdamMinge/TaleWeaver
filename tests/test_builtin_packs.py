import pytest
from taleweaver_engine.content import Archetype
from taleweaver_engine.dice import Dice
from taleweaver_engine.economy.rewards import RewardTier, reward_item
from taleweaver_engine.packs import ResolvedPack, parse_pack, resolve_pack
from taleweaver_server.adapters.packs.files import BUILTIN_PACKS_DIR, read_pack_dir

EXPECTED_MIN_ENTRIES = {"warhammer_fantasy": 1620, "witcher": 990}  # ~90% of today's counts


def resolve_builtin(pack_id: str) -> ResolvedPack:
    parsed = parse_pack(read_pack_dir(BUILTIN_PACKS_DIR / pack_id))
    return resolve_pack(pack_id, {pack_id: parsed})


@pytest.mark.parametrize("pack_id", sorted(EXPECTED_MIN_ENTRIES))
def test_builtin_pack_resolves_cleanly(pack_id: str) -> None:
    resolved = resolve_builtin(pack_id)
    assert len(resolved.registry) >= EXPECTED_MIN_ENTRIES[pack_id]
    assert resolved.registry.all_of(Archetype)
    assert resolved.setting


def test_warhammer_currency() -> None:
    assert resolve_builtin("warhammer_fantasy").currency == "gold crowns"


def test_builtin_economy_sanity() -> None:
    resolved = resolve_builtin("warhammer_fantasy")
    assert reward_item(RewardTier.FAIR, 1, resolved.registry, Dice(1), resolved.rewards) is not None
