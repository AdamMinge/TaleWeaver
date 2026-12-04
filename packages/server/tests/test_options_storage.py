"""Game options are stored without their defaults, so an older server (a rollback) can
still read games created by a newer one: its GameOptions forbids keys it doesn't know."""

from taleweaver_server.adapters.db.repositories import options_json
from taleweaver_server.domain.models import GameOptions


def test_default_options_store_nothing_new() -> None:
    stored = options_json(GameOptions(narration_language="Polski"))
    assert stored == {"narration_language": "Polski"}
    assert GameOptions.model_validate(stored) == GameOptions(narration_language="Polski")


def test_set_models_are_stored_and_read_back() -> None:
    options = GameOptions(main_model="claude-sonnet-5-5", cheap_model="claude-opus-5")
    stored = options_json(options)
    assert stored == {"main_model": "claude-sonnet-5-5", "cheap_model": "claude-opus-5"}
    assert GameOptions.model_validate(stored) == options
