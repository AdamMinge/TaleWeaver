import pytest
from taleweaver_client.commands import LOCAL_COMMANDS
from taleweaver_client.input import RunLocal, Send, parse_input
from taleweaver_protocol import Action, Command

TWO = ["Take the marsh road", "Ask about Haske"]


@pytest.mark.parametrize(
    ("text", "suggestions", "expected"),
    [
        ("", [], None),
        ("   ", TWO, None),
        ("look around", [], Send(Action(text="look around"))),
        ("  look  ", [], Send(Action(text="look"))),
        ("/party", [], Send(Command(name="party"))),
        ("/inventory  potion", [], Send(Command(name="inventory", args=["potion"]))),
        ("/", [], Send(Command(name=""))),
        ("/q", [], Send(Command(name="q"))),  # one name per command: not quit
        ("/QUIT", [], RunLocal(LOCAL_COMMANDS["quit"], [])),
        ("/exit", [], Send(Command(name="exit"))),
        ("/clear", [], RunLocal(LOCAL_COMMANDS["clear"], [])),
        ("/journal", [], Send(Command(name="journal"))),
        ("2", TWO, Send(Action(text="Ask about Haske"))),
        ("3", TWO, Send(Action(text="3"))),
        ("1", [], Send(Action(text="1"))),
        ("0", TWO, Send(Action(text="0"))),
    ],
)
def test_parse_input(text: str, suggestions: list[str], expected: object) -> None:
    assert parse_input(text, suggestions) == expected
