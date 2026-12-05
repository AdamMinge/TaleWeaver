"""Talking to the play socket in tests: hello, receive, a fight's intents."""

from taleweaver_protocol import (
    PROTOCOL_VERSION,
    CommandCatalog,
    ErrorMessage,
    Hello,
    ScreenIntent,
    ScreenState,
    ServerMessage,
    StatusLine,
    TurnDone,
    parse_server_message,
)


def receive_any(ws) -> ServerMessage:  # type: ignore[no-untyped-def]
    return parse_server_message(ws.receive_text())


def receive(ws) -> ServerMessage:  # type: ignore[no-untyped-def]
    """The next message that isn't a status line (most tests don't care about those)."""
    while isinstance(message := receive_any(ws), StatusLine | CommandCatalog):
        pass
    return message


def hello(ws, version: str = PROTOCOL_VERSION) -> ServerMessage:  # type: ignore[no-untyped-def]
    ws.send_text(Hello(protocol_version=version).model_dump_json())
    return receive(ws)


def until_done(ws) -> list[ServerMessage]:  # type: ignore[no-untyped-def]
    """Everything up to and including the turn's TurnDone (or an error)."""
    seen = [receive(ws)]
    while not isinstance(seen[-1], TurnDone | ErrorMessage):
        seen.append(receive(ws))
    return seen


def intent(ws, label: str) -> ServerMessage:  # type: ignore[no-untyped-def]
    """Pick the first choice starting with `label` on the screen last seen."""
    intent = ScreenIntent(screen="fight", choice=fight_choices[label], step=fight_step[0])
    ws.send_text(intent.model_dump_json())
    return receive(ws)


fight_choices: dict[str, int] = {}


fight_step = [0]


def remember(screen: ServerMessage) -> ScreenState:
    assert isinstance(screen, ScreenState)
    fight_choices.clear()
    fight_step[0] = screen.view.step
    for c in reversed(screen.view.choices):
        fight_choices[c.label.split()[0]] = c.index
    return screen
