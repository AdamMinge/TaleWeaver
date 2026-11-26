"""The shipped Docker stack: what the services need to actually work."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((ROOT / "deploy" / "compose.yml").read_text())
DOCKERFILE = (ROOT / "deploy" / "server.Dockerfile").read_text()


def test_the_model_cache_is_writable_by_the_service_user() -> None:
    lines = DOCKERFILE.splitlines()
    user = next(i for i, line in enumerate(lines) if line.startswith("USER "))
    prepared = [i for i, line in enumerate(lines) if "/models" in line and "chown" in line]
    assert prepared and prepared[0] < user


def test_api_and_worker_share_the_embedding_model() -> None:
    for name in ("api", "worker"):
        service = COMPOSE["services"][name]
        assert "models:/models" in service.get("volumes", []), name
        assert service["environment"]["TALEWEAVER_EMBED_CACHE_DIR"] == "/models", name


def test_the_worker_restarts_after_a_crash() -> None:
    assert COMPOSE["services"]["worker"].get("restart") == "unless-stopped"
