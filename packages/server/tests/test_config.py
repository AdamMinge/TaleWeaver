import pytest
from taleweaver_server.config import SettingsError, load_settings

BASE = {"database_url": "postgresql+asyncpg://u:p@h/db"}


def test_dev_accepts_a_placeholder_secret() -> None:
    s = load_settings(**BASE, token_secret="change-me")
    assert s.environment == "dev"


@pytest.mark.parametrize("secret", ["change-me", "CHANGE-ME", "short"])
def test_prod_refuses_weak_token_secret_without_echoing_it(secret: str) -> None:
    with pytest.raises(SettingsError) as e:
        load_settings(
            **BASE, environment="prod", token_secret=secret, admin_password="a strong admin pw"
        )
    assert "token_secret" in str(e.value)
    assert secret not in str(e.value)


STRONG = {"token_secret": "x" * 40, "admin_password": "a strong admin pw"}


def test_prod_accepts_strong_secrets() -> None:
    load_settings(**BASE, environment="prod", **STRONG)


@pytest.mark.parametrize("admin_password", [None, "change-me", "short", "change-me-admin-pw"])
def test_prod_requires_a_strong_admin_password(admin_password: str | None) -> None:
    with pytest.raises(SettingsError) as e:
        load_settings(
            **BASE, environment="prod", token_secret="x" * 40, admin_password=admin_password
        )
    assert "admin_password" in str(e.value)
    if admin_password:
        assert admin_password not in str(e.value)


def test_missing_required_setting_is_a_settings_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TALEWEAVER_DATABASE_URL", raising=False)
    with pytest.raises(SettingsError, match="database_url"):
        load_settings(token_secret="x" * 40, _env_file=None)


def test_reads_prefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TALEWEAVER_DATABASE_URL", BASE["database_url"])
    monkeypatch.setenv("TALEWEAVER_TOKEN_SECRET", "y" * 40)
    monkeypatch.setenv("TALEWEAVER_PORT", "9000")
    assert load_settings(_env_file=None).port == 9000
