import os
from pathlib import Path

import pytest
from taleweaver_client import config
from taleweaver_client.config import Credentials, CredentialStore


def store(tmp_path: Path) -> CredentialStore:
    return CredentialStore(tmp_path / "taleweaver" / "credentials.json")


def test_round_trip_and_permissions(tmp_path: Path) -> None:
    s = store(tmp_path)
    assert s.load() is None
    creds = Credentials(server_url="https://tw.example", username="mira", token="secret-token")
    s.save(creds)
    assert s.load() == creds
    if os.name != "nt":
        assert (s.path.stat().st_mode & 0o777) == 0o600


@pytest.mark.parametrize("content", ["{not json", "[]", '{"token": 1}', "", '{"server_url": 5}'])
def test_corrupt_or_wrong_shape_file_is_not_logged_in(tmp_path: Path, content: str) -> None:
    s = store(tmp_path)
    s.path.parent.mkdir(parents=True)
    s.path.write_text(content)
    assert s.load() is None
    s.save(Credentials(server_url="https://tw.example"))
    assert s.load() == Credentials(server_url="https://tw.example")


def test_forget_token_keeps_server_and_name(tmp_path: Path) -> None:
    s = store(tmp_path)
    s.save(Credentials(server_url="https://tw.example", username="mira", token="t"))
    s.forget_token()
    assert s.load() == Credentials(server_url="https://tw.example", username="mira", token=None)
    store(tmp_path / "other").forget_token()  # nothing saved yet: fine


def test_save_is_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = store(tmp_path)
    s.save(Credentials(server_url="https://old.example"))

    def broken_replace(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(OSError):
        s.save(Credentials(server_url="https://new.example"))
    monkeypatch.undo()
    assert s.load() == Credentials(server_url="https://old.example")
    assert [p.name for p in s.path.parent.iterdir()] == ["credentials.json"]


@pytest.mark.parametrize("url", ["https://[::1", "not a url", "ftp://tw.example", ""])
def test_a_bad_server_url_is_not_logged_in(tmp_path: Path, url: str) -> None:
    s = store(tmp_path)
    s.path.parent.mkdir(parents=True)
    s.path.write_text(f'{{"server_url": "{url}", "token": "t"}}')
    assert s.load() is None


def test_the_token_never_shows_in_repr() -> None:
    creds = Credentials(server_url="https://tw.example", username="mira", token="secret-token")
    assert "secret-token" not in repr(creds)
    assert "secret-token" not in str(creds)


def test_default_store_uses_the_roaming_app_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_path(name: str, **kwargs: object) -> Path:
        seen.update(kwargs, name=name)
        return Path("/somewhere") / name

    monkeypatch.setattr(config.platformdirs, "user_config_path", fake_path)
    assert config.default_store().path == Path("/somewhere/taleweaver/credentials.json")
    assert seen == {"name": "taleweaver", "appauthor": False, "roaming": True}


def test_settings_round_trip_and_a_damaged_file_is_the_defaults(tmp_path: Path) -> None:
    from taleweaver_client.config import ClientSettings, SettingsStore

    s = SettingsStore(tmp_path / "taleweaver" / "settings.json")
    assert s.load() == ClientSettings()
    s.save(ClientSettings(theme="light"))
    assert s.load().theme == "light"
    s.path.write_text("{oops")
    assert s.load() == ClientSettings()
