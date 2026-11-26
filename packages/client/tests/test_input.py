import pytest
from taleweaver_client.input import Local, Send, parse_input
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
        ("/inv  potion", [], Send(Command(name="inv", args=["potion"]))),
        ("/", [], Send(Command(name=""))),
        ("/q", [], Local("quit")),
        ("/QUIT", [], Local("quit")),
        ("2", TWO, Send(Action(text="Ask about Haske"))),
        ("3", TWO, Send(Action(text="3"))),
        ("1", [], Send(Action(text="1"))),
        ("0", TWO, Send(Action(text="0"))),
    ],
)
def test_parse_input(text: str, suggestions: list[str], expected: object) -> None:
    assert parse_input(text, suggestions) == expected
