"""The mechanic screens, drawn in place under the story; `Screens` makes them for play."""

from taleweaver_protocol import CampView, LootView

from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen
from .camp import CampScreen
from .loot import LootScreen


class Screens:
    """The real screens (play's tests pass fakes)."""

    def __init__(self, io: TermIO, theme: Theme) -> None:
        self._io, self._theme = io, theme

    def camp(self, view: CampView) -> InlineScreen:
        return CampScreen(self._io, self._theme, view)

    def loot(self, view: LootView) -> InlineScreen:
        return LootScreen(self._io, self._theme, view)
