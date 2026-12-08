"""`/model`: an admin switches this game's models between turns, to try a local model
against a cloud one while playing. It saves what the admin panel's game page saves (with
the same checks and audit), so the next turn's calls go to the new models."""

from collections.abc import Sequence

from taleweaver_protocol import ArgChoice, Panel, ServerMessage

from taleweaver_server.domain.llm import provider_named_by

from .admin_games import SetGameModels
from .command_base import CommandContext, CommandError
from .model_choices import ModelChoices
from .settings import LiveSettings

USAGE = "/model [main] [cheap] | reset"
SERVERS = " (server's)"


class ModelCommand:
    name = "model"
    usage = USAGE
    help = "this game's models: show, set or reset (admins)"
    admin_only = True

    def __init__(self, set_models: SetGameModels, choices: ModelChoices, live: LiveSettings):
        self._set_models, self._choices, self._live = set_models, choices, live

    def suggestions(self) -> list[ArgChoice]:
        """What the command line offers: every model the server knows it can call."""
        return [ArgChoice(value=m, note=provider_named_by(m) or "") for m in self._choices.known()]

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        if len(args) > 2:  # noqa: PLR2004 - main and cheap
            raise CommandError(f"usage: {USAGE}")
        game_id = ctx.world.game.id
        if args:
            if [a.lower() for a in args] == ["reset"]:
                main = cheap = ""
            else:
                main, cheap = args[0], args[-1]
            await self._set_models.execute(ctx.user, game_id, main, cheap)
        await self._choices.refresh()
        async with ctx.uow_factory() as uow:
            game = await uow.games.get(game_id)
        if game is None:
            raise CommandError("This game is gone.")
        own = bool(game.options.main_model and game.options.cheap_model)
        main, cheap = self._live.models_for(game)
        mark = "" if own else SERVERS
        rows = [
            ("Main", main + mark),
            ("Cheap", cheap + mark),
            ("Providers", ", ".join(sorted(self._choices.providers))),
            ("Choices", ", ".join(self._choices.known())),
        ]
        return [Panel(panel="model", title="Models", rows=rows)]
