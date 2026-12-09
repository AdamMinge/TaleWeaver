"""The deploy files, read as files (Compose is never run here: it would print .env)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"


def test_the_image_builds_and_serves_the_web_client() -> None:
    docker = (DEPLOY / "server.Dockerfile").read_text()
    assert "FROM node:22" in docker and "AS web" in docker
    assert "npm ci" in docker and "npm run build" in docker
    assert "COPY --from=web /web/dist /web" in docker
    assert "TALEWEAVER_WEB_DIR=/web" in docker
    assert "wheels" not in docker.lower()  # the terminal client is gone
    ignored = (ROOT / ".dockerignore").read_text().split()
    for path in ("web/node_modules", "web/dist", "web/test-results"):
        assert path in ignored, path


import re  # noqa: E402
import subprocess  # noqa: E402

import yaml  # noqa: E402

PROD = DEPLOY / "compose.prod.yml"


def prod() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(PROD.read_text())


def test_only_caddy_publishes_ports() -> None:
    services = prod()["services"]
    assert set(services) == {"caddy", "db", "api", "worker", "picture-worker"}
    published = {name for name, s in services.items() if s.get("ports")}
    assert published == {"caddy"}
    assert {"80:80", "443:443"} <= set(services["caddy"]["ports"])


def test_prod_services_run_in_prod_and_restart() -> None:
    services = prod()["services"]
    for name in ("api", "worker"):
        env = services[name]["environment"]
        assert env["TALEWEAVER_ENVIRONMENT"] == "prod", name
    assert services["api"]["environment"]["TALEWEAVER_FORWARDED_ALLOW_IPS"] == "*"
    assert services["worker"]["command"] == OTHER_WORK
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
        "in a browser",
    ):
        assert topic in notes, topic


def test_restore_never_leaves_a_half_restored_database() -> None:
    text = (DEPLOY / "restore.sh").read_text()
    assert "deploy/backup.sh" in text  # a safety dump first
    assert "DROP SCHEMA public CASCADE" in text and "CREATE SCHEMA public" in text
    assert "--exit-on-error" in text and "--single-transaction" in text
    assert "trap" in text and "start api worker" in text


def test_backups_are_private_and_never_committed() -> None:
    backup = (DEPLOY / "backup.sh").read_text()
    assert "umask 077" in backup and "trap" in backup  # no world-readable dumps, no .partial left
    assert "backups/" in (ROOT / ".gitignore").read_text().split()
    assert "backups" in (ROOT / ".dockerignore").read_text()
    notes = (ROOT / "docs" / "deploy.md").read_text()
    assert "run it once by hand" in notes.lower()
    assert "/client" not in notes  # players use the browser now


def test_the_database_gets_only_its_own_settings_and_prod_has_its_own_name() -> None:
    compose = prod()
    db = compose["services"]["db"]
    assert "env_file" not in db
    assert db["environment"] == {
        "POSTGRES_USER": "${POSTGRES_USER:?set POSTGRES_USER in .env}",
        "POSTGRES_PASSWORD": "${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}",
        "POSTGRES_DB": "${POSTGRES_DB:?set POSTGRES_DB in .env}",
    }
    dev = yaml.safe_load((DEPLOY / "compose.yml").read_text())
    assert compose["name"] != dev["name"]


DEV = DEPLOY / "compose.yml"
PICTURE_WORKER = ["taleweaver-worker", "--kinds", "picture"]
OTHER_WORK = ["taleweaver-worker", "--kinds", "memory_pass,embed,recap"]


def test_compose_has_comfyui_and_picture_worker_under_images_profile() -> None:
    dev = yaml.safe_load(DEV.read_text())
    services = dev["services"]
    comfy = services["comfyui"]
    assert comfy["profiles"] == ["images"]
    assert comfy["build"]["dockerfile"] == "deploy/comfyui.Dockerfile"
    (device,) = comfy["deploy"]["resources"]["reservations"]["devices"]
    assert device["driver"] == "nvidia" and "gpu" in device["capabilities"]
    assert "comfy-models:/models" in comfy["volumes"] and "comfy-models" in dev["volumes"]
    assert comfy["ports"] == ["127.0.0.1:8188:8188"]
    pictures = services["picture-worker"]
    assert pictures["profiles"] == ["images"] and pictures["command"] == PICTURE_WORKER
    assert pictures["environment"]["TALEWEAVER_IMAGES_URL"] == "http://comfyui:8188"
    assert services["worker"]["command"] == OTHER_WORK
    assert "profiles" not in services["api"] and "profiles" not in services["worker"]


def test_prod_has_a_picture_worker_for_a_remote_comfyui() -> None:
    services = prod()["services"]
    pictures = services["picture-worker"]
    assert pictures["profiles"] == ["images"] and pictures["command"] == PICTURE_WORKER
    assert pictures["environment"]["TALEWEAVER_ENVIRONMENT"] == "prod"
    assert services["worker"]["command"] == OTHER_WORK
    assert "comfyui" not in services  # the GPU is elsewhere: reached through Tailscale


def test_the_comfyui_image_downloads_its_model_and_listens() -> None:
    docker = (DEPLOY / "comfyui.Dockerfile").read_text()
    assert "FROM pytorch/pytorch:" in docker and "COMFYUI_VERSION=v" in docker
    entry = (DEPLOY / "comfyui-start.sh").read_text()
    assert entry.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in entry
    assert "sd_xl_base_1.0.safetensors" in entry and "/models/checkpoints" in entry
    assert "--listen 0.0.0.0 --port 8188" in entry
    assert (
        subprocess.run(["bash", "-n", str(DEPLOY / "comfyui-start.sh")], check=False).returncode
        == 0
    )


SDXL_SHA256 = "31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b"


def test_comfyui_checks_its_model_and_runs_as_its_own_user() -> None:
    docker = (DEPLOY / "comfyui.Dockerfile").read_text()
    assert "useradd" in docker and "comfy" in docker
    entry = (DEPLOY / "comfyui-start.sh").read_text()
    assert SDXL_SHA256 in entry and "sha256sum -c" in entry  # a bad download never loads
    assert "setpriv --reuid=comfy --regid=comfy --init-groups" in entry  # root only to start


def test_env_example_lists_image_settings() -> None:
    example = (ROOT / ".env.example").read_text()
    for key in ("TALEWEAVER_IMAGES_URL", "TALEWEAVER_IMAGES_TOKEN", "TALEWEAVER_IMAGES_CHECKPOINT"):
        assert re.search(rf"^#?\s*{key}=", example, re.M), key


def test_deploy_notes_cover_pictures() -> None:
    notes = (ROOT / "docs" / "deploy.md").read_text()
    for topic in ("## Pictures", "--profile images", "comfyui.Dockerfile", "TALEWEAVER_IMAGES_URL"):
        assert topic in notes, topic
    # ComfyUI has no password: published on localhost only, reached over the tailnet
    assert "-p 127.0.0.1:8188:8188" in notes and "tailscale serve" in notes
    assert "-p 8188:8188" not in notes


def test_the_api_stays_one_process() -> None:
    """Live connections, the login throttle and the picture allowance are in memory."""
    from types import SimpleNamespace

    from taleweaver_server.entrypoints.serve import uvicorn_options

    notes = (ROOT / "docs" / "deploy.md").read_text()
    assert "The API runs as one process, and must stay one" in notes
    settings = SimpleNamespace(host="0.0.0.0", port=8000, forwarded_allow_ips="*")
    options = uvicorn_options(settings)  # type: ignore[arg-type]
    assert "workers" not in options
    for name in ("compose.yml", "compose.prod.yml"):
        api = yaml.safe_load((ROOT / "deploy" / name).read_text())["services"]["api"]
        assert "replicas" not in api.get("deploy", {}), name
        assert "scale" not in api, name


class _ComposeLoader(yaml.SafeLoader):
    """Reads Compose's `!override` tag as the value it carries."""


_ComposeLoader.add_constructor(
    "!override",
    lambda loader, node: loader.construct_sequence(node),  # type: ignore[arg-type]
)


def test_the_home_network_file_only_opens_the_api_to_the_lan() -> None:
    lan = yaml.load((DEPLOY / "compose.lan.yml").read_text(), Loader=_ComposeLoader)
    assert lan["services"] == {"api": {"ports": ["0.0.0.0:8000:8000"]}}
    assert "ports: !override" in (DEPLOY / "compose.lan.yml").read_text()  # replaced, not added
    notes = (ROOT / "docs" / "deploy.md").read_text()
    assert "docker compose -f deploy/compose.yml -f deploy/compose.lan.yml up -d" in notes
    assert "bypass the host's firewall" in notes


def test_compose_has_ollama_under_the_local_profile() -> None:
    dev = yaml.safe_load(DEV.read_text())
    services = dev["services"]
    ollama = services["ollama"]
    assert ollama["profiles"] == ["local"]
    assert ollama["image"] == "ollama/ollama:0.40.21"
    assert ollama["ports"] == ["127.0.0.1:11434:11434"]  # no password: keep it local
    assert "ollama-models:/root/.ollama" in ollama["volumes"] and "ollama-models" in dev["volumes"]
    (device,) = ollama["deploy"]["resources"]["reservations"]["devices"]
    assert device["driver"] == "nvidia" and "gpu" in device["capabilities"]
    for name in ("api", "worker"):
        assert "profiles" not in services[name]


def test_ollama_fits_the_gms_prompts() -> None:
    """Ollama's OpenAI API takes no context size, and its default (4096) silently cuts a
    GM prompt in half: the server's own default must hold one, with room to grow."""
    env = yaml.safe_load(DEV.read_text())["services"]["ollama"]["environment"]
    assert int(env["OLLAMA_CONTEXT_LENGTH"]) >= 16384
    assert env["OLLAMA_FLASH_ATTENTION"] == "1" and env["OLLAMA_KV_CACHE_TYPE"] == "q8_0"


def test_env_example_lists_local_settings() -> None:
    example = (ROOT / ".env.example").read_text()
    for key in (
        "TALEWEAVER_LOCAL_URL",
        "TALEWEAVER_LOCAL_API_KEY",
        "TALEWEAVER_LOCAL_TIMEOUT",
        "TALEWEAVER_LOCAL_REASONING_EFFORT",
    ):
        assert re.search(rf"^#?\s*{key}=", example, re.M), key


def test_deploy_notes_cover_local_models() -> None:
    notes = (ROOT / "docs" / "deploy.md").read_text()
    for topic in ("## A local model", "ollama pull", "local/qwen3:8b", "/model", "--profile local"):
        assert topic in notes, topic
    assert "TALEWEAVER_LOCAL_URL=http://ollama:11434/v1" in notes
    assert "-p 11434:11434" not in notes  # Ollama has no password either


def test_ollama_pulls_its_models_when_it_starts() -> None:
    """One command starts a local model: the service pulls OLLAMA_PULL (qwen3:4b unless
    the shell says otherwise) once its server is up, and a failed pull (offline) doesn't
    stop it. It stops promptly: the shell passes docker's TERM on to the server."""
    ollama = yaml.safe_load(DEV.read_text())["services"]["ollama"]
    assert ollama["environment"]["OLLAMA_PULL"] == "${OLLAMA_PULL:-qwen3:4b}"
    shell, flag, script = ollama["entrypoint"]
    assert (shell, flag) == ("/bin/sh", "-c")
    assert "ollama serve &" in script and 'ollama pull "$$model" ||' in script
    assert "trap" in script and "TERM" in script and "wait" in script
    plain = script.replace("$$", "$")  # compose's escape for a literal $
    assert subprocess.run(["sh", "-n", "-c", plain], check=False).returncode == 0


def test_the_server_user_has_a_home_for_model_downloads() -> None:
    """The embedding model comes from Hugging Face, whose downloader keeps its state under
    the user's home: without one, the model file never arrived and every memory search
    fell back to words after ~40 s of retries."""
    docker = (DEPLOY / "server.Dockerfile").read_text()
    assert re.search(r"useradd [^\n]*--create-home[^\n]* taleweaver", docker)
