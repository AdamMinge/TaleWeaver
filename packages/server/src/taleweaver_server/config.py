"""Server settings from the environment (prefix TALEWEAVER_) or a .env file.

Secrets are SecretStr and error messages name settings, never their values.
"""

from typing import Any, Literal

from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_PROD_SECRET_LENGTH = 32
_PLACEHOLDER_SECRETS = frozenset({"change-me", "changeme", "secret", "dev"})


class SettingsError(Exception):
    """The server cannot start with these settings."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TALEWEAVER_", env_file=".env", extra="ignore")

    environment: Literal["dev", "test", "prod"] = "dev"
    database_url: str
    token_secret: SecretStr
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    host: str = "0.0.0.0"  # listens on all interfaces inside its container
    port: int = 8000


def check_production(settings: Settings) -> None:
    secret = settings.token_secret.get_secret_value()
    if len(secret) < MIN_PROD_SECRET_LENGTH or secret.lower() in _PLACEHOLDER_SECRETS:
        raise SettingsError(
            f"token_secret is too weak for prod: use at least {MIN_PROD_SECRET_LENGTH} "
            "random characters (e.g. `openssl rand -hex 32`)"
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
    if settings.environment == "prod":
        check_production(settings)
    return settings
