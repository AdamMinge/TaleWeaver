"""The mechanic screens, drawn in place under the story; `Screens` makes them for play."""

from taleweaver_protocol import CampView, FightView, GearView, LevelUpView, LootView, ShopView

from ..io import TermIO
from ..theme import Theme
from .base import InlineScreen
from .camp import CampScreen
from .fight import FightScreen, Pick
from .gear import GearScreen
from .gear import Send as SendGear
from .levelup import LevelUpScreen
from .levelup import Send as SendLevelUp
from .loot import LootScreen
from .shop import Send as SendShop
from .shop import ShopScreen


class Screens:
    """The real screens (play's tests pass fakes)."""

    def __init__(self, io: TermIO, theme: Theme) -> None:
        self._io, self._theme = io, theme

    def camp(self, view: CampView) -> InlineScreen:
        return CampScreen(self._io, self._theme, view)

    def loot(self, view: LootView) -> InlineScreen:
        return LootScreen(self._io, self._theme, view)

    def fight(self, view: FightView, pick: Pick) -> FightScreen:
        return FightScreen(self._io, self._theme, view, pick)

    def shop(self, view: ShopView, send: SendShop) -> ShopScreen:
        return ShopScreen(self._io, self._theme, view, send)

    def gear(self, view: GearView, send: SendGear) -> GearScreen:
        return GearScreen(self._io, self._theme, view, send)

    def levelup(self, view: LevelUpView, send: SendLevelUp) -> LevelUpScreen:
        return LevelUpScreen(self._io, self._theme, view, send)
