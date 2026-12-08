"""Luck: a few points a party spends to tip the odds. `/luck` makes the next roll lucky (two
dice, the better kept; the point is spent when it rolls); `/fate <what>` asks the GM to make
a small thing true, and spends a point only if the GM agrees. A night's rest brings one
back (resolve.world)."""

from collections.abc import Sequence
from dataclasses import replace

from taleweaver_protocol import Notice, ServerMessage

from taleweaver_server.domain.models import GameStatus

from .command_base import CommandContext, CommandError
from .views import status_line

ARMED = "✦ Your next roll is lucky: two dice, the better kept."
PUT_AWAY = "Luck put away: your next roll is a plain one."
NO_LUCK = "You have no luck left. A night's rest brings a point back."
ENDED = "This story has ended."


class LuckCommand:
    name = "luck"
    usage = "/luck"
    help = "make your next roll lucky (two dice, the better kept), or put luck away"
    admin_only = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        game_id = ctx.world.game.id
        async with ctx.uow_factory() as uow:
            await uow.lock_game(game_id)
            game = await uow.games.get(game_id)
            if game is None or game.status == GameStatus.ENDED:
                raise CommandError(ENDED)
            state = await uow.games.get_state(game_id)
            if not state.lucky and state.luck <= 0:
                raise CommandError(NO_LUCK)
            state = state.model_copy(update={"lucky": not state.lucky})
            await uow.games.save_state(state)
            await uow.commit()
        said = ARMED if state.lucky else PUT_AWAY
        return [Notice(text=said), status_line(replace(ctx.world, state=state))]
