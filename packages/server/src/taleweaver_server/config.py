"""Server settings from the environment (prefix TALEWEAVER_) or a .env file.

Secrets are SecretStr and error messages name settings, never their values.
"""

from decimal import Decimal
from typing import Any, Literal

from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from taleweaver_server.domain.llm import provider_named_by

MIN_PROD_SECRET_LENGTH = 32
MIN_PROD_ADMIN_PASSWORD_LENGTH = 12
_PLACEHOLDER_SECRETS = frozenset({"change-me", "changeme", "secret", "dev"})
_PLACEHOLDER_PASSWORDS = frozenset({"change-me", "changeme", "admin", "password"})


class SettingsError(Exception):
    """The server cannot start with these settings."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TALEWEAVER_", env_file=".env", extra="ignore")

    environment: Literal["dev", "test", "prod"] = "dev"
    database_url: str
    token_secret: SecretStr
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    admin_username: str = "admin"
    admin_password: SecretStr | None = None  # set: the admin account is created at start-up
    llm_provider: Literal["anthropic", "openai", "local", "replay", "none"] = "anthropic"
    replay_script: str = ""  # replay: the JSON file of scripted replies (tests only)
    main_model: str = ""  # "": the provider's default (see entrypoints.wiring.DEFAULT_MODELS)
    cheap_model: str = ""
    # A local model server speaking the OpenAI-compatible Chat Completions API (Ollama,
    # llama.cpp, LM Studio, vLLM): its base URL ("": none), a key if it wants one, how long
    # one call may take, and a reasoning_effort to send ("": none sent).
    local_url: str = ""
    local_api_key: SecretStr | None = None
    local_timeout: float = 600
    local_reasoning_effort: str = ""
    default_daily_limit_usd: Decimal = Decimal("2.00")
    default_monthly_limit_usd: Decimal = Decimal("20.00")
    embedder: Literal["fastembed", "none"] = "fastembed"  # "none": memory search is full-text
    embed_cache_dir: str = ""  # where the embedding model is kept ("": the library's default)
    web_dir: str = ""  # the built web client (web/dist) served at / ("": none)
    host: str = "0.0.0.0"  # listens on all interfaces inside its container
    # Who may say, in X-Forwarded-* headers, that the request came over HTTPS: the reverse
    # proxy. "*" only where nothing but the proxy can reach the server (the prod Compose).
    forwarded_allow_ips: str = "127.0.0.1"
    port: int = 8000
    # Pictures: a ComfyUI address ("": pictures off), a token for a proxy in front of it,
    # and the model to draw with (a file in ComfyUI's models/checkpoints).
    images_url: str = ""
    images_token: SecretStr | None = None
    images_checkpoint: str = "sd_xl_base_1.0.safetensors"


def _placeholder(value: str, known: frozenset[str]) -> bool:
    """A known placeholder, or anything still saying "change-me" (as .env.example does)."""
    lowered = value.lower()
    return lowered in known or "change-me" in lowered or "changeme" in lowered


def check_production(settings: Settings) -> None:
    secret = settings.token_secret.get_secret_value()
    if len(secret) < MIN_PROD_SECRET_LENGTH or _placeholder(secret, _PLACEHOLDER_SECRETS):
        raise SettingsError(
            f"token_secret is too weak for prod: use at least {MIN_PROD_SECRET_LENGTH} "
            "random characters (e.g. `openssl rand -hex 32`)"
        )
    admin = settings.admin_password.get_secret_value() if settings.admin_password else ""
    if len(admin) < MIN_PROD_ADMIN_PASSWORD_LENGTH or _placeholder(admin, _PLACEHOLDER_PASSWORDS):
        raise SettingsError(
            f"admin_password must be set for prod: at least {MIN_PROD_ADMIN_PASSWORD_LENGTH} "
            "characters, not a placeholder"
        )


def check_images(settings: Settings) -> None:
    url = settings.images_url
    if url and not url.lower().startswith(("http://", "https://")):
        raise SettingsError("images_url must be an http:// or https:// address (or empty)")


def _set(secret: SecretStr | None) -> bool:
    return secret is not None and bool(secret.get_secret_value())


def available_providers(settings: Settings) -> frozenset[str]:
    """The providers a call can go to: a key for a cloud one, a URL for the local one."""
    found = {
        "anthropic": _set(settings.anthropic_api_key),
        "openai": _set(settings.openai_api_key),
        "local": bool(settings.local_url.strip()),
    }
    return frozenset(name for name, ok in found.items() if ok)


def check_models(settings: Settings) -> None:
    """A model of a provider that isn't set up would fail every turn: refuse to start.
    The default provider's own models pass even without its key (the GM is just off)."""
    if settings.llm_provider == "local" and not all(
        provider_named_by(m) == "local" for m in (settings.main_model, settings.cheap_model)
    ):
        raise SettingsError(
            "llm_provider local needs main_model and cheap_model: name local models, such "
            "as local/qwen3:8b"
        )
    usable = available_providers(settings) | {settings.llm_provider}
    for setting in ("main_model", "cheap_model"):
        model = getattr(settings, setting)
        provider = provider_named_by(model)
        if provider is not None and provider not in usable:
            raise SettingsError(
                f"{setting} names a {provider} model, but llm_provider is "
                f"{settings.llm_provider} and {provider} isn't set up: change one, or leave "
                f"{setting} empty for the provider's default"
            )


def check_replay(settings: Settings) -> None:
    """Scripted replies are for tests: never a real game's game master."""
    if settings.environment == "prod":
        raise SettingsError("llm_provider replay is for tests: it can't run in prod")
    if not settings.replay_script:
        raise SettingsError("llm_provider replay needs replay_script (a JSON file of replies)")


def load_settings(**overrides: Any) -> Settings:
    try:
        settings = Settings(**overrides)
    except ValidationError as e:
        problems = ", ".join(
            f"{'.'.join(str(p) for p in err['loc'])} ({err['msg']})"
            for err in e.errors(include_input=False, include_url=False)
        )
        raise SettingsError(f"invalid or missing settings: {problems}") from None
    if settings.llm_provider == "replay":
        check_replay(settings)
    elif settings.llm_provider != "none":
        check_models(settings)
    if settings.environment == "prod":
        check_production(settings)
    check_images(settings)
    return settings
