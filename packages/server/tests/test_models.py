from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from taleweaver_engine.packs import PackFiles
from taleweaver_server.domain.errors import NotFoundError
from taleweaver_server.domain.models import (
    GameClock,
    GameOptions,
    PackFilesModel,
    RollFrequency,
    User,
    UserRole,
)


def test_game_options_defaults_and_rolls_enum() -> None:
    options = GameOptions()
    assert (options.narration_language, options.suggestions, options.rolls, options.permadeath) == (
        "English",
        True,
        RollFrequency.NORMAL,
        False,
    )
    with pytest.raises(ValidationError):
        GameOptions(rolls="lots")  # type: ignore[arg-type]


def test_game_clock_bounds() -> None:
    GameClock(day=1, hour=23)
    with pytest.raises(ValidationError):
        GameClock(day=1, hour=24)
    with pytest.raises(ValidationError):
        GameClock(day=0, hour=8)


def test_pack_files_model_round_trips_engine_pack_files() -> None:
    files = PackFiles(manifest="id: p\n", entries={"a.yaml": "[]"}, setting="# P")
    assert PackFilesModel.from_pack_files(files).to_pack_files() == files


def test_not_found_message() -> None:
    e = NotFoundError("game", "42")
    assert (str(e), e.what, e.id) == ("unknown game: 42", "game", "42")


def test_models_are_frozen() -> None:
    user = User(
        id=uuid4(),
        username="mira",
        role=UserRole.PLAYER,
        password_hash=None,
        created_at=datetime.now(UTC),
    )
    with pytest.raises(ValidationError):
        user.username = "x"  # type: ignore[misc]


def test_pack_version_new_copies_the_manifest() -> None:
    from datetime import UTC, datetime

    from taleweaver_engine.packs import PackFiles
    from taleweaver_engine.packs.manifest import PackManifest
    from taleweaver_server.domain.models import PackVersion

    manifest = PackManifest(
        schema_version=1, id="moor", name="Moor", version=3, description="Fog and peat."
    )
    files = PackFiles(manifest="id: moor", entries={"a.yaml": "[]"}, setting="Wet.")
    now = datetime(2026, 12, 7, tzinfo=UTC)
    v = PackVersion.new(
        manifest, files, checksum="abc", revision=2, published=True, builtin=False, now=now
    )
    assert (v.pack_id, v.revision, v.manifest_version) == ("moor", 2, 3)
    assert (v.name, v.description, v.checksum) == ("Moor", "Fog and peat.", "abc")
    assert (v.published, v.builtin, v.created_at) == (True, False, now)
    assert v.files.to_pack_files() == files
