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


import re  # noqa: E402
import subprocess  # noqa: E402

import yaml  # noqa: E402

PROD = DEPLOY / "compose.prod.yml"


def prod() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(PROD.read_text())


def test_only_caddy_publishes_ports() -> None:
    services = prod()["services"]
    assert set(services) == {"caddy", "db", "api", "worker"}
    published = {name for name, s in services.items() if s.get("ports")}
    assert published == {"caddy"}
    assert {"80:80", "443:443"} <= set(services["caddy"]["ports"])


def test_prod_services_run_in_prod_and_restart() -> None:
    services = prod()["services"]
    for name in ("api", "worker"):
        env = services[name]["environment"]
        assert env["TALEWEAVER_ENVIRONMENT"] == "prod", name
    assert services["api"]["environment"]["TALEWEAVER_FORWARDED_ALLOW_IPS"] == "*"
    assert services["worker"]["command"] == ["taleweaver-worker"]
    for name, service in services.items():
        assert service["restart"] == "unless-stopped", name


def test_postgres_is_private_with_a_volume() -> None:
    compose = prod()
    db = compose["services"]["db"]
    assert "ports" not in db and "pgdata:/var/lib/postgresql/data" in db["volumes"]
    assert {"pgdata", "models", "caddy_data", "caddy_config"} <= set(compose["volumes"])


def test_caddy_proxies_to_the_api_with_the_domain() -> None:
    caddy = prod()["services"]["caddy"]
    assert caddy["environment"] == {
        "TALEWEAVER_DOMAIN": "${TALEWEAVER_DOMAIN:?set TALEWEAVER_DOMAIN in .env}"
    }
    assert "env_file" not in caddy  # Caddy never sees a secret
    caddyfile = (DEPLOY / "Caddyfile").read_text()
    assert "{$TALEWEAVER_DOMAIN}" in caddyfile and "reverse_proxy api:8000" in caddyfile


def test_no_secret_values_in_the_prod_file() -> None:
    text = PROD.read_text()
    for word in ("PASSWORD", "SECRET", "API_KEY"):
        for line in text.splitlines():
            if word in line:
                assert "${" in line or line.strip().startswith("#"), line
    assert not re.search(r"postgresql\+asyncpg://\w+:\w+@", text)


def test_backup_scripts_are_valid_bash() -> None:
    for script in ("backup.sh", "restore.sh"):
        path = DEPLOY / script
        checked = subprocess.run(
            ["bash", "-n", str(path)], capture_output=True, text=True, check=False
        )
        assert checked.returncode == 0, checked.stderr
        text = path.read_text()
        assert text.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in text
        assert "compose.prod.yml" in text


def test_env_example_lists_every_prod_key() -> None:
    example = (ROOT / ".env.example").read_text()
    for key in (
        "TALEWEAVER_DOMAIN",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "POSTGRES_DB",
        "TALEWEAVER_DATABASE_URL",
        "TALEWEAVER_TOKEN_SECRET",
        "TALEWEAVER_ADMIN_PASSWORD",
    ):
        assert re.search(rf"^#?\s*{key}=", example, re.M), key


def test_deploy_notes_cover_the_three_ways_and_backups() -> None:
    notes = (ROOT / "docs" / "deploy.md").read_text()
    for topic in (
        "Caddy",
        "Cloudflare Tunnel",
        "Tailscale",
        "backup.sh",
        "restore.sh",
        "cron",
        "docker compose --env-file .env -f deploy/compose.prod.yml up -d --build",
        "/client",
    ):
        assert topic in notes, topic
