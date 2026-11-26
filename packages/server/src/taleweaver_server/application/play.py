"""What the play connection can do before the GM brain exists: panels and a placeholder."""

from collections.abc import Callable
from uuid import UUID

from taleweaver_protocol import Panel, ServerMessage, StoryBlock, TurnDone

from taleweaver_server.domain.errors import DomainError

from .games import GameWorld, LoadGameWorld
from .metering import CostReport
from .views import cost_panel, help_panel, inventory_panel, party_panel, sheet_panel

PLACEHOLDER = "The game master isn't here yet — they arrive in a later update."

_PANELS: dict[str, Callable[[GameWorld], Panel]] = {
    "party": party_panel,
    "inventory": inventory_panel,
    "inv": inventory_panel,
    "sheet": sheet_panel,
}


class PlayCommands:
    def __init__(self, load_world: LoadGameWorld, cost_report: CostReport) -> None:
        self._load_world = load_world
        self._cost_report = cost_report

    async def panel(self, game_id: UUID, owner_id: UUID, name: str) -> Panel:
        key = name.lstrip("/").lower()
        if key == "help":
            return help_panel()
        if key == "cost":
            return cost_panel(await self._cost_report.execute(owner_id))
        build = _PANELS.get(key)
        if build is None:
            raise DomainError(f"unknown command: /{key}")
        return build(await self._load_world.execute(game_id, owner_id=owner_id))

    def placeholder_reply(self, text: str) -> list[ServerMessage]:
        return [
            StoryBlock(seq=None, kind="player", text=text),
            StoryBlock(seq=None, kind="system", text=PLACEHOLDER),
            TurnDone(),
        ]
