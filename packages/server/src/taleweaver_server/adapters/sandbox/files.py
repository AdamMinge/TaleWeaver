"""Scenarios from a folder of YAML files; a file's name (without `.yaml`) is its id.
Read once, at start: a broken scenario fails the server's start with its file name."""

from pathlib import Path

import yaml
from pydantic import ValidationError

from taleweaver_server.domain.sandbox import Scenario

SCENARIOS_DIR = Path(__file__).resolve().parents[2] / "sandbox_scenarios"


class FileScenarios:
    def __init__(self, folder: Path) -> None:
        self._by_id: dict[str, Scenario] = {}
        for path in sorted(folder.glob("*.yaml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                self._by_id[path.stem] = Scenario.model_validate({**data, "id": path.stem})
            except (ValidationError, yaml.YAMLError, TypeError) as e:
                raise ValueError(f"{path.name}: {e}") from e

    def all(self) -> list[Scenario]:
        return list(self._by_id.values())

    def get(self, id: str) -> Scenario | None:
        return self._by_id.get(id)
