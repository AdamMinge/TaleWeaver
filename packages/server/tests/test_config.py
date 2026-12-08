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


@pytest.mark.parametrize(
    ("provider", "setting", "model"),
    [
        ("openai", "main_model", "claude-opus-5-5"),
        ("openai", "cheap_model", "claude-haiku-5-5"),
        ("anthropic", "main_model", "gpt-6.2-astra"),
    ],
)
def test_a_model_from_the_other_provider_fails_fast(
    provider: str, setting: str, model: str
) -> None:
    with pytest.raises(SettingsError, match=setting):
        load_settings(
            database_url="postgresql+asyncpg://u:p@h/d",
            token_secret="t" * 40,
            _env_file=None,
            llm_provider=provider,
            **{setting: model},
        )


def test_uvicorn_trusts_forwarding_headers_only_from_the_configured_proxies() -> None:
    from taleweaver_server.entrypoints.serve import uvicorn_options

    settings = load_settings(
        database_url="postgresql+asyncpg://u@h/d", token_secret="t" * 40, _env_file=None
    )
    assert uvicorn_options(settings)["forwarded_allow_ips"] == "127.0.0.1"
    behind = load_settings(
        database_url="postgresql+asyncpg://u@h/d",
        token_secret="t" * 40,
        _env_file=None,
        forwarded_allow_ips="*",
    )
    options = uvicorn_options(behind)
    assert options["forwarded_allow_ips"] == "*" and options["proxy_headers"] is True


@pytest.mark.parametrize("url", ["comfyui:8188", "ftp://box/", "javascript:alert(1)"])
def test_images_url_must_be_http(url: str) -> None:
    with pytest.raises(SettingsError, match="images_url") as e:
        load_settings(**BASE, token_secret="change-me", images_url=url)
    assert url not in str(e.value)


def test_images_are_off_by_default_and_take_an_http_address() -> None:
    off = load_settings(**BASE, token_secret="change-me")
    assert off.images_url == "" and off.images_checkpoint == "sd_xl_base_1.0.safetensors"
    on = load_settings(**BASE, token_secret="change-me", images_url="http://comfyui:8188")
    assert on.images_url == "http://comfyui:8188"


def test_a_play_socket_frame_is_capped_well_below_uvicorns_default() -> None:
    from taleweaver_server.entrypoints.serve import uvicorn_options

    settings = load_settings(
        database_url="postgresql+asyncpg://u@h/d", token_secret="t" * 40, _env_file=None
    )
    assert uvicorn_options(settings)["ws_max_size"] == 64 * 1024


def local(**kw: object) -> object:
    return load_settings(
        database_url="postgresql+asyncpg://u:p@h/d", token_secret="t" * 40, _env_file=None, **kw
    )


def test_providers_are_available_when_configured() -> None:
    from taleweaver_server.config import available_providers

    both = local(openai_api_key="k", local_url="http://ollama:11434/v1")
    assert available_providers(both) == {"openai", "local"}  # type: ignore[arg-type]
    assert available_providers(local()) == frozenset()  # type: ignore[arg-type]
    blank = local(openai_api_key="", local_url="")
    assert available_providers(blank) == frozenset()  # type: ignore[arg-type]


def test_a_local_default_needs_local_models() -> None:
    with pytest.raises(SettingsError, match="local models"):
        local(llm_provider="local", local_url="http://x/v1")
    with pytest.raises(SettingsError, match="local models"):
        local(llm_provider="local", local_url="http://x/v1", main_model="local/a", cheap_model="")
    ok = local(
        llm_provider="local",
        local_url="http://x/v1",
        main_model="local/qwen3:8b",
        cheap_model="local/qwen3:4b",
    )
    assert ok.main_model == "local/qwen3:8b"  # type: ignore[attr-defined]


def test_a_default_model_must_belong_to_an_available_provider() -> None:
    with pytest.raises(SettingsError, match="local"):
        local(llm_provider="openai", openai_api_key="k", main_model="local/qwen3:8b")
    local(  # a local main model beside an OpenAI cheap one: both available
        llm_provider="openai",
        openai_api_key="k",
        local_url="http://x/v1",
        main_model="local/qwen3:8b",
        cheap_model="gpt-6-luna",
    )
    local(llm_provider="openai", main_model="gpt-6-luna")  # no key yet: the GM is just off


def test_local_settings_have_their_defaults() -> None:
    s = local()
    assert (s.local_url, s.local_api_key, s.local_timeout, s.local_reasoning_effort) == (  # type: ignore[attr-defined]
        "",
        None,
        600,
        "",
    )
