"""Starting a game: a pack, then a class, then the hero's name, a title and a premise."""

from typing import ClassVar

from taleweaver_protocol import ArchetypeInfo, NewGameRequest, PackInfo
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.widgets import Button, Footer, Input, OptionList, Static, TextArea
from textual.widgets.option_list import Option

from ..api import ApiError
from .base import BaseScreen

TOP_ATTRIBUTES = 2


def describe_class(a: ArchetypeInfo) -> str:
    best = sorted(a.attributes.items(), key=lambda kv: -kv[1])[:TOP_ATTRIBUTES]
    return f"{a.name} — " + ", ".join(f"{k} {v}" for k, v in best)


class NewGameScreen(BaseScreen):
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "back", "Back")]

    def __init__(self) -> None:
        super().__init__()
        self._pack_choices: list[PackInfo] = []
        self._archetype_choices: list[ArchetypeInfo] = []
        self._chosen_pack: PackInfo | None = None
        self._chosen: ArchetypeInfo | None = None
        self._step = 1

    def compose(self) -> ComposeResult:
        yield Static("New game", classes="title")
        with Vertical(id="step-1"):
            yield Static("Choose a world", classes="label")
            yield OptionList(id="packs")
        with Vertical(id="step-2"):
            yield Static("Choose your class", classes="label")
            yield OptionList(id="archetypes")
        with Vertical(id="step-3"):
            yield Static("Your hero's name", classes="label")
            yield Input(id="hero")
            yield Static("A title for this tale", classes="label")
            yield Input(id="title")
            yield Static("How does it begin? (optional)", classes="label")
            yield TextArea(id="premise")
            yield Button("Start", id="start", variant="primary")
        yield Static("", id="error")
        yield Footer()

    def on_mount(self) -> None:
        self._show(1)
        self.run_worker(self._load_packs(), exclusive=True)

    def _show(self, step: int) -> None:
        self._step = step
        for n in (1, 2, 3):
            self.query_one(f"#step-{n}").display = n == step
        focus = {1: "#packs", 2: "#archetypes", 3: "#hero"}[step]
        self.query_one(focus).focus()

    async def _load_packs(self) -> None:
        try:
            self._pack_choices = await self.tw.api().packs()
        except ApiError as e:
            self.show_error(str(e))
            return
        packs = self.query_one("#packs", OptionList)
        packs.add_options(
            [Option(f"{p.name} — {p.description}".rstrip(" —")) for p in self._pack_choices]
        )
        if self._pack_choices:
            packs.highlighted = 0

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "packs":
            self._chosen_pack = self._pack_choices[event.option_index]
            self.run_worker(self._load_classes(self._chosen_pack.pack_id), exclusive=True)
        elif event.option_list.id == "archetypes":
            self._chosen = self._archetype_choices[event.option_index]
            self._show(3)

    async def _load_classes(self, pack_id: str) -> None:
        try:
            self._archetype_choices = await self.tw.api().archetypes(pack_id)
        except ApiError as e:
            self.show_error(str(e))
            return
        classes = self.query_one("#archetypes", OptionList)
        classes.clear_options()
        classes.add_options([Option(describe_class(a)) for a in self._archetype_choices])
        if self._archetype_choices:
            classes.highlighted = 0
        self._show(2)

    def action_back(self) -> None:
        if self._step == 1:
            self.app.pop_screen()
        else:
            self._show(self._step - 1)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "start":
            self.run_worker(self._start(), exclusive=True)

    async def _start(self) -> None:
        from .play import PlayScreen  # noqa: PLC0415 - screens refer to each other

        if self._chosen_pack is None or self._chosen is None:
            return
        title = self.query_one("#title", Input).value.strip()
        request = NewGameRequest(
            pack_id=self._chosen_pack.pack_id,
            archetype_id=self._chosen.id,
            hero_name=self.query_one("#hero", Input).value.strip(),
            title=title,
            premise=self.query_one("#premise", TextArea).text.strip(),
        )
        try:
            game_id = await self.tw.api().create_game(request)
        except ApiError as e:
            self.show_error(str(e))
            return
        self.app.call_later(self.app.switch_screen, PlayScreen(game_id, title))
