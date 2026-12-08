"""The play WebSocket: handshake, one live connection per game, then actions and commands."""

import asyncio
import logging
from collections.abc import Awaitable
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ValidationError
from taleweaver_protocol import (
    CLOSE_BAD_HANDSHAKE,
    CLOSE_INCOMPATIBLE,
    CLOSE_NOT_FOUND,
    CLOSE_UNAUTHORIZED,
    PROTOCOL_VERSION,
    Action,
    Command,
    CommandCatalog,
    ErrorMessage,
    GearIntent,
    Hello,
    LevelUpIntent,
    ScreenIntent,
    ShopIntent,
    Welcome,
    is_compatible,
    parse_client_message,
)

from taleweaver_server.application.accounts import Authenticate
from taleweaver_server.application.brain.game_master import NO_GM_IN_TEST, GameMaster
from taleweaver_server.application.commands import CommandRegistry
from taleweaver_server.application.fight import FightService
from taleweaver_server.application.games import GameWorld, LoadGameWorld, OwnedGame
from taleweaver_server.application.gear import GearService, GearStep
from taleweaver_server.application.levelup import LevelUpService, LevelUpStep
from taleweaver_server.application.metering import SpendLimitError
from taleweaver_server.application.play import PlayCommands
from taleweaver_server.application.trade import TradeService, TradeStep
from taleweaver_server.application.views import game_summary, status_line, story_block
from taleweaver_server.domain.errors import DomainError, NotFoundError, UnauthorizedError
from taleweaver_server.domain.llm import LLMError, LLMUnavailableError
from taleweaver_server.domain.models import User
from taleweaver_server.entrypoints.wiring import Services

from .deps import ws_token
from .sessions import PlaySessions, SessionSink

HELLO_TIMEOUT_SECONDS = 10
OLDEST_CLIENT = (1, 6)  # released together: older clients can't show what this server sends
GM_OFF = "The game master is off on this server."
TURN_FAILED = "Something went wrong with that turn — nothing changed. Please try again."
MAX_FATE = 300  # characters a fate may ask for
FATE_HOW = "Say what luck should make true, in a few words: /fate a boat waits under the bridge"
log = logging.getLogger(__name__)

router = APIRouter()


async def _send(ws: WebSocket, message: BaseModel) -> None:
    await ws.send_text(message.model_dump_json())


async def _refuse(ws: WebSocket, code: int, error: str, message: str) -> None:
    await _send(ws, ErrorMessage(code=error, message=message))
    await ws.close(code=code)


async def _receive_text(ws: WebSocket) -> str | None:
    """The next text frame; None for a binary frame; WebSocketDisconnect when closed."""
    message = await ws.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    text = message.get("text")
    return text if isinstance(text, str) else None


CATALOG_SINCE = (1, 8)


def _speaks(version: str, since: tuple[int, int]) -> bool:
    try:
        major, minor = (int(part) for part in version.split("."))
    except ValueError:
        return False
    return (major, minor) >= since


def _compatible(version: str) -> bool:
    try:
        if not is_compatible(PROTOCOL_VERSION, version):
            return False
        major, minor = (int(part) for part in version.split("."))
    except ValueError:
        return False
    return (major, minor) >= OLDEST_CLIENT


async def _authorize(
    ws: WebSocket, services: Services, game_id: UUID
) -> tuple[User, GameWorld, str] | None:
    """The caller, their game and their token, or None after refusing (bad token: 4003;
    not theirs: 4004)."""
    try:
        token = ws_token(ws)
        user = await services.authenticate.execute(token)
    except UnauthorizedError as e:
        await _refuse(ws, CLOSE_UNAUTHORIZED, "unauthorized", str(e))
        return None
    try:
        return user, await services.load_world.execute(game_id, owner_id=user.id), token
    except NotFoundError as e:
        await _refuse(ws, CLOSE_NOT_FOUND, "not_found", str(e))
        return None


async def _handshake(ws: WebSocket) -> Hello | None:
    """The first frame must be a compatible Hello (else 4000 / 4009, and None)."""
    try:
        raw = await asyncio.wait_for(_receive_text(ws), HELLO_TIMEOUT_SECONDS)
        first = parse_client_message(raw) if raw is not None else None
    except (TimeoutError, ValidationError, WebSocketDisconnect):
        first = None
    if not isinstance(first, Hello):
        await ws.close(code=CLOSE_BAD_HANDSHAKE)
        return None
    if not _compatible(first.protocol_version):
        message = f"the server speaks protocol {PROTOCOL_VERSION}; please update taleweaver"
        await _refuse(ws, CLOSE_INCOMPATIBLE, "incompatible_protocol", message)
        return None
    return first


async def _gm(sessions: PlaySessions, game_id: UUID, work: Awaitable[object]) -> None:
    """Run a GM step; whatever goes wrong becomes an error message, never a dead socket."""
    try:
        await work
    except SpendLimitError as e:
        error = ErrorMessage(code="spend_limit", message=str(e))
    except DomainError as e:  # written for players
        error = ErrorMessage(code="turn_refused", message=str(e))
    except LLMUnavailableError as e:
        error = ErrorMessage(code="gm_unavailable", message=e.player_message)
    except LLMError as e:
        error = ErrorMessage(code="gm_trouble", message=e.player_message)
    except Exception:
        log.exception("a turn failed in game %s", game_id)  # never with the player's words
        error = ErrorMessage(code="turn_failed", message=TURN_FAILED)
    else:
        return
    await sessions.send(game_id, error)


@dataclass(frozen=True)
class _Table:
    """One connection's view: who plays which game, and what answers them."""

    ws: WebSocket
    user: User
    world: GameWorld
    commands: PlayCommands
    registry: CommandRegistry
    gm: GameMaster | None
    sessions: PlaySessions
    load_world: LoadGameWorld
    fights: FightService
    trade: TradeService
    gear: GearService
    levelup: LevelUpService
    token: str  # checked again before each message: a disabled or reset player is closed
    authenticate: Authenticate
    owned_game: OwnedGame  # and a deleted (or archived) game
    wants_catalog: bool = False  # the client speaks 1.8: it gets the command catalogue
    test: bool = False  # a test-mode game: no game master, ever (no model call)
    last_catalog: list[CommandCatalog | None] = field(default_factory=lambda: [None])

    @property
    def game_id(self) -> UUID:
        return self.world.game.id

    @property
    def owner_id(self) -> UUID:
        return self.world.game.owner_id

    def sink(self) -> SessionSink:
        return SessionSink(self.sessions, self.game_id)


async def _still_signed_in(t: _Table) -> bool:
    """A disabled player, or one whose password was reset, is closed at their next message
    (the socket was authorized once, at connect)."""
    try:
        await t.authenticate.execute(t.token)
    except UnauthorizedError as e:
        await _refuse(t.ws, CLOSE_UNAUTHORIZED, "unauthorized", str(e))
        return False
    try:
        await t.owned_game.execute(t.game_id, t.owner_id)
    except NotFoundError as e:
        await _refuse(t.ws, CLOSE_NOT_FOUND, "not_found", str(e))
        return False
    return True


async def _status(t: _Table) -> None:
    """The hero at a glance, freshly computed: after anything that may have changed it."""
    try:
        world = await t.load_world.execute(t.game_id, owner_id=t.owner_id)
    except NotFoundError:  # archived meanwhile: nothing to show
        return
    await t.sessions.send(t.game_id, status_line(world))
    if t.wants_catalog:  # older clients would refuse a message type they don't know
        catalog = t.registry.catalog(world, t.user)
        if catalog != t.last_catalog[0]:
            t.last_catalog[0] = catalog
            await _send(t.ws, catalog)


async def _intent(t: _Table, intent: ScreenIntent) -> None:
    """A fight choice: the screen (and an ending's aftermath) go out through the sink."""
    try:
        await t.fights.act(t.game_id, t.owner_id, intent.choice, intent.step, t.sink())
    except DomainError as e:  # FightError among them: written for players
        await _send(t.ws, ErrorMessage(code="bad_intent", message=str(e)))
    except Exception:
        log.exception("a fight step failed in game %s", t.game_id)
        await _send(t.ws, ErrorMessage(code="turn_failed", message=TURN_FAILED))


async def _screen_step(t: _Table, intent: ShopIntent | GearIntent | LevelUpIntent) -> None:
    """A shop, gear or level-up change: the story lines it left, then the screen."""
    try:
        step: TradeStep | GearStep | LevelUpStep
        if isinstance(intent, ShopIntent):
            step = await t.trade.act(t.game_id, t.owner_id, intent)
        elif isinstance(intent, GearIntent):
            step = await t.gear.act(t.game_id, t.owner_id, intent)
        else:
            step = await t.levelup.act(t.game_id, t.owner_id, intent)
    except DomainError as e:  # TradeError among them: written for players
        await _send(t.ws, ErrorMessage(code="bad_intent", message=str(e)))
        return
    except Exception:
        log.exception("a %s step failed in game %s", intent.type, t.game_id)
        await _send(t.ws, ErrorMessage(code="turn_failed", message=TURN_FAILED))
        return
    for block in step.blocks:
        await t.sessions.send(t.game_id, story_block(block))
    await _send(t.ws, step.screen)


async def _show_fight(t: _Table) -> None:
    """The fight's screen, when one is going on (on connect)."""
    screen = await t.fights.view(t.game_id, t.owner_id)
    if screen is not None:
        await _send(t.ws, screen)


async def _command(t: _Table, command: Command) -> None:
    name = command.name.lstrip("/").lower()
    if name in {"retry", "fate"}:
        fate = " ".join(command.args).strip()
        if t.test:
            await _send(t.ws, ErrorMessage(code="gm_off", message=NO_GM_IN_TEST))
        elif t.gm is None:
            await _send(t.ws, ErrorMessage(code="gm_off", message=GM_OFF))
        elif name == "retry":
            await _gm(t.sessions, t.game_id, t.gm.retell(t.game_id, t.owner_id, t.sink()))
        elif not fate or len(fate) > MAX_FATE:
            await _send(t.ws, ErrorMessage(code="bad_command", message=FATE_HOW))
        else:
            turn = t.gm.take_turn(t.game_id, t.owner_id, fate, t.sink(), fate=True)
            await _gm(t.sessions, t.game_id, turn)
        return
    for reply in await t.registry.run(t.game_id, t.user, command.name, command.args):
        await _send(t.ws, reply)


async def _answer(t: _Table, raw: str | None) -> None:
    try:
        if raw is None:
            raise ValueError("binary frame")
        message = parse_client_message(raw)
    except ValueError:  # pydantic's ValidationError is a ValueError
        await _send(t.ws, ErrorMessage(code="bad_message", message="that message isn't valid"))
        return
    if isinstance(message, Action):
        if t.test:
            await _send(t.ws, ErrorMessage(code="gm_off", message=NO_GM_IN_TEST))
        elif t.gm is None:
            for reply in await t.commands.placeholder_reply(t.game_id, message.text):
                await _send(t.ws, reply)
        else:
            await _gm(
                t.sessions, t.game_id, t.gm.take_turn(t.game_id, t.owner_id, message.text, t.sink())
            )
    elif isinstance(message, Command):
        await _command(t, message)
    elif isinstance(message, ScreenIntent):
        await _intent(t, message)
    elif isinstance(message, ShopIntent | GearIntent | LevelUpIntent):
        await _screen_step(t, message)
    else:
        await _send(t.ws, ErrorMessage(code="bad_message", message="already said hello"))


@router.websocket("/games/{game_id}/play")
async def play(ws: WebSocket, game_id: UUID) -> None:
    services: Services = ws.app.state.services
    sessions: PlaySessions = ws.app.state.sessions
    commands: PlayCommands = ws.app.state.play_commands
    await ws.accept()
    authorized = await _authorize(ws, services, game_id)
    if authorized is None:
        return
    user, world, token = authorized
    hello = await _handshake(ws)
    if hello is None:
        return
    welcome = Welcome(game=game_summary(world.game, world.party[0]), currency=world.game.currency)
    try:  # first: once attached, a running turn may stream to this socket
        await _send(ws, welcome)
    except (WebSocketDisconnect, RuntimeError):  # gone already
        return
    await sessions.attach(game_id, ws)
    try:
        for block in await commands.backlog(game_id, hello.after_seq):  # after attaching
            await _send(ws, block)
        test = bool(world.game.options.sandbox)
        table = _Table(
            ws,
            user,
            world,
            commands,
            services.commands,
            None if test else services.game_master,
            sessions,
            services.load_world,
            services.sandbox_fights if test else services.fights,
            services.trade,
            services.gear,
            services.levelup,
            token,
            services.authenticate,
            services.owned_game,
            wants_catalog=_speaks(hello.protocol_version, CATALOG_SINCE),
            test=test,
        )
        recap = services.show_recap.execute(game_id, table.owner_id, table.sink())
        await _gm(sessions, game_id, recap)  # "Previously: …" after a while away
        if table.gm is not None:  # a new game opens on its first connection
            await _gm(sessions, game_id, table.gm.opening(game_id, table.owner_id, table.sink()))
        await _gm(sessions, game_id, _show_fight(table))  # a fight going on: back to it
        await _status(table)
        while True:  # one message at a time: an action sent mid-turn waits for the turn
            raw = await _receive_text(ws)
            if not await _still_signed_in(table):
                return
            await _answer(table, raw)
            await _status(table)
    except (WebSocketDisconnect, RuntimeError):  # closed by the client, or taken over
        pass
    finally:
        sessions.detach(game_id, ws)
