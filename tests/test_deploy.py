"""The deploy files, read as files (Compose is never run here: it would print .env)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"


def test_the_image_builds_and_serves_the_client_wheels() -> None:
    docker = (DEPLOY / "server.Dockerfile").read_text()
    assert "AS wheels" in docker
    assert "uv build --wheel --package taleweaver-protocol" in docker
    assert (
        "uv build --wheel --package taleweaver " in docker
        or "--package taleweaver --out-dir" in docker
    )
    assert "COPY --from=wheels /client-wheels /client-wheels" in docker
    assert "TALEWEAVER_CLIENT_WHEELS_DIR=/client-wheels" in docker
