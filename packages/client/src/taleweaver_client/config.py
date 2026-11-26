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

import platformdirs
from pydantic import BaseModel, ConfigDict, ValidationError

APP_NAME = "taleweaver"
FILE_NAME = "credentials.json"
OWNER_ONLY = 0o600


class Credentials(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    server_url: str
    username: str | None = None
    token: str | None = None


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
    return CredentialStore(platformdirs.user_config_path(APP_NAME) / FILE_NAME)
