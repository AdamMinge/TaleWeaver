from uuid import UUID

import pytest
from taleweaver_client.connection import play_url, reason_for

GAME = UUID("00000000-0000-0000-0000-00000000000a")


@pytest.mark.parametrize(
    ("code", "retry", "words"),
    [
        (4001, False, "somewhere else"),
        (4003, False, "log in again"),
        (4004, False, "no longer exists"),
        (4009, False, "taleweaver update"),
        (4000, False, "didn't understand"),
        (1000, True, "closed the connection"),
        (1001, True, "closed the connection"),
        (1006, True, "Connection lost"),
        (None, True, "Connection lost"),
    ],
)
def test_reason_table(code: int | None, retry: bool, words: str) -> None:
    reason = reason_for(code)
    assert (reason.code, reason.retry) == (code, retry)
    assert words in reason.message


@pytest.mark.parametrize(
    ("base", "url"),
    [
        ("http://localhost:8000", f"ws://localhost:8000/api/v1/games/{GAME}/play"),
        ("https://tw.example/", f"wss://tw.example/api/v1/games/{GAME}/play"),
        ("tw.example", f"wss://tw.example/api/v1/games/{GAME}/play"),
    ],
)
def test_play_url(base: str, url: str) -> None:
    assert play_url(base, GAME) == url
