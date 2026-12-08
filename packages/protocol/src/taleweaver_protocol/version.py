"""The wire protocol's version and the rule for which versions can talk to each other."""

from typing import Final

PROTOCOL_VERSION: Final[str] = "1.12"
# 1.1: NarrationChunk; 1.2: StoryBlock.tone, StatusLine; 1.3: ScreenState, ScreenIntent (fights)
# 1.4: fight details, LootView; 1.5: ShopIntent, ShopView; 1.6: gear, level-up and camp
# 1.7: PackInfo.default; 1.8: StoryBlock.turn, CommandCatalog
# 1.9: test mode (ScenarioInfo, SandboxGame, GameSummary.sandbox); 1.10: FightChoice action/target
# 1.11: pictures (UserInfo.pictures, picture paths on views)
# 1.12: speaker portraits, roll details, fight approaches, luck (StatusLine.luck)
_PARTS: Final = 2  # MAJOR.MINOR


def _major(version: str) -> int:
    parts = version.split(".")
    if len(parts) != _PARTS or not all(p.isdecimal() for p in parts):
        raise ValueError(f"protocol version must be MAJOR.MINOR, got {version!r}")
    return int(parts[0])


def is_compatible(client: str, server: str) -> bool:
    """Client and server can talk when their major versions are equal."""
    return _major(client) == _major(server)
