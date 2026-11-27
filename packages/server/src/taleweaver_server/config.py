"""Server settings from the environment (prefix TALEWEAVER_) or a .env file.

Secrets are SecretStr and error messages name settings, never their values.
"""

from decimal import Decimal
from typing import Any, Literal

from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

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
    llm_provider: Literal["anthropic", "openai", "none"] = "anthropic"
    main_model: str = ""  # "": the provider's default (see entrypoints.wiring.DEFAULT_MODELS)
    cheap_model: str = ""
    default_daily_limit_usd: Decimal = Decimal("2.00")
    default_monthly_limit_usd: Decimal = Decimal("20.00")
    embedder: Literal["fastembed", "none"] = "fastembed"  # "none": memory search is full-text
    embed_cache_dir: str = ""  # where the embedding model is kept ("": the library's default)
    host: str = "0.0.0.0"  # listens on all interfaces inside its container
    port: int = 8000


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


_PROVIDER_PREFIXES = {"anthropic": ("claude-",), "openai": ("gpt-", "o1", "o3", "o4", "chatgpt")}


def check_models(settings: Settings) -> None:
    """A model named for the other provider would fail every turn: refuse to start."""
    for setting in ("main_model", "cheap_model"):
        model = getattr(settings, setting)
        for provider, prefixes in _PROVIDER_PREFIXES.items():
            if provider != settings.llm_provider and model.startswith(prefixes):
                raise SettingsError(
                    f"{setting} names a {provider} model, but llm_provider is "
                    f"{settings.llm_provider}: change one, or leave {setting} empty for the "
                    "provider's default"
                )


def load_settings(**overrides: Any) -> Settings:
    try:
        settings = Settings(**overrides)
    except ValidationError as e:
        problems = ", ".join(
            f"{'.'.join(str(p) for p in err['loc'])} ({err['msg']})"
            for err in e.errors(include_input=False, include_url=False)
        )
        raise SettingsError(f"invalid or missing settings: {problems}") from None
    if settings.llm_provider != "none":
        check_models(settings)
    if settings.environment == "prod":
        check_production(settings)
    return settings
