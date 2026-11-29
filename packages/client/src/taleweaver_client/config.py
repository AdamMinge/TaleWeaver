"""Where the client remembers the server and the login: one small file per OS user.

`platformdirs` picks the place (e.g. %APPDATA%\\taleweaver on Windows,
~/.config/taleweaver on Linux). The file is written atomically and, on POSIX, readable
only by its owner. A damaged file simply means "not logged in".
"""

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

APP_NAME = "taleweaver"
FILE_NAME = "credentials.json"
OWNER_ONLY = 0o600


class Credentials(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    server_url: str
    username: str | None = None
    token: str | None = Field(default=None, repr=False)  # never in reprs or tracebacks

    @field_validator("server_url")
    @classmethod
    def _http_url(cls, v: str) -> str:
        parts = urlsplit(v)  # raises ValueError on e.g. "https://[::1"
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("server_url must be an http(s) address")
        return v


class CredentialStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Credentials | None:
        try:
            return Credentials.model_validate(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError, ValidationError):  # missing, unreadable, not JSON, wrong shape
            return None

    def save(self, credentials: Credentials) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".credentials-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(credentials.model_dump_json())
            if os.name != "nt":
                os.chmod(tmp, OWNER_ONLY)
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def forget_token(self) -> None:
        current = self.load()
        if current is not None and current.token is not None:
            self.save(current.model_copy(update={"token": None}))


def default_store() -> CredentialStore:
    # %APPDATA%\\taleweaver on Windows (roaming, no "author" folder), ~/.config/taleweaver on Linux.
    folder = platformdirs.user_config_path(APP_NAME, appauthor=False, roaming=True)
    return CredentialStore(folder / FILE_NAME)


SETTINGS_FILE = "settings.json"


class ClientSettings(BaseModel):
    """What the player chose for this client (kept beside the login)."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    theme: Literal["dark", "light"] | None = None


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> ClientSettings:
        try:
            return ClientSettings.model_validate(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError, ValidationError):  # missing or damaged: the defaults
            return ClientSettings()

    def save(self, settings: ClientSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".settings-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(settings.model_dump_json())
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise


def default_settings_store() -> SettingsStore:
    return SettingsStore(default_store().path.parent / SETTINGS_FILE)
