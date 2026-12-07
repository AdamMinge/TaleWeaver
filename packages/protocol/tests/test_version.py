import pytest
from taleweaver_protocol import PROTOCOL_VERSION, is_compatible


def test_current_version() -> None:
    assert PROTOCOL_VERSION == "1.11"


@pytest.mark.parametrize(
    ("client", "server", "ok"),
    [
        ("1.0", "1.0", True),
        ("1.0", "1.7", True),
        ("1.4", "1.0", True),
        ("1.0", "2.0", False),
        ("2.1", "1.9", False),
    ],
)
def test_same_major_is_compatible(client: str, server: str, ok: bool) -> None:
    assert is_compatible(client, server) is ok


@pytest.mark.parametrize("bad", ["", "1", "x.0", "1.0.0", "1.x"])
def test_malformed_version_raises(bad: str) -> None:
    with pytest.raises(ValueError):
        is_compatible(bad, "1.0")
