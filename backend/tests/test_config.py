"""Tests for application settings."""

import re
from decimal import Decimal
from pathlib import Path

import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from app.core import config
from app.core.config import Settings, get_settings, secrets_dir

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"


def test_addresses_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://example.test:6380/2")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db.test:5433/name")

    settings = Settings(_env_file=None)

    assert settings.redis_url.host == "example.test"
    assert settings.redis_url.port == 6380
    assert settings.database_url.host == "db.test"
    assert settings.database_url.port == 5433


@pytest.mark.parametrize("name", ["REDIS_URL", "DATABASE_URL", "JWT_SECRET", "OPENAI_API_KEY"])
def test_missing_value_is_rejected(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REDIS_URL", "http://example.test"),
        ("DATABASE_URL", "postgresql://u:p@db.test/name"),  # would pick a blocking driver
        ("LOG_LEVEL", "LOUD"),
        ("JWT_SECRET", "x" * 31),  # too short
        ("JWT_SECRET", "change-me-to-a-long-random-string"),  # everyone can read this one
        ("ACCESS_TOKEN_MINUTES", "0"),
        ("REFRESH_TOKEN_DAYS", "-1"),
        ("OPENAI_API_KEY", "sk-..."),  # the example value
        ("OPENAI_MODEL", "gpt-6.3-astra"),  # 80 times the price of Luna
        ("LANGFUSE_HOST", "not an address"),
        ("DAILY_COST_LIMIT_USD", "0"),
        ("MAX_UPLOAD_MB", "0"),
        ("MAX_DOCUMENTS_PER_USER", "0"),
        ("ANSWER_CACHE_TTL_SECONDS", "0"),
        ("ANSWER_CACHE_TTL_SECONDS", "86401"),  # more than a day
        ("ANSWER_CACHE_TIMEOUT_SECONDS", "0"),
        ("ANSWER_CACHE_TIMEOUT_SECONDS", "6"),  # nobody should wait that long for a cache
        ("MAX_VIDEO_SECONDS", "-1"),
        ("MAX_PDF_PAGES", "0"),
        ("CHROMA_URL", "chroma:8000"),
        ("DAILY_COST_LIMIT_USD", "NaN"),
    ],
)
def test_invalid_value_is_rejected(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_error_message_does_not_reveal_the_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "mysql://user:hunter2@db.test/name")

    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)

    assert "hunter2" not in str(error.value)


def test_settings_are_loaded_once() -> None:
    assert get_settings() is get_settings()


def test_env_example_lists_every_setting_with_a_valid_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names = {name.upper() for name in Settings.model_fields}
    assert names <= dotenv_values(ENV_EXAMPLE).keys()

    # Only the file counts, except for secrets whose example value must be refused.
    secrets = {"JWT_SECRET", "OPENAI_API_KEY"}
    for name in names - secrets:
        monkeypatch.delenv(name, raising=False)
    Settings(_env_file=ENV_EXAMPLE)  # raises an error if a value is invalid

    for name in secrets:
        with monkeypatch.context() as only_here:
            only_here.delenv(name)
            with pytest.raises(ValidationError, match=f"{name} is still the example value"):
                Settings(_env_file=ENV_EXAMPLE)


def test_secrets_are_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-langfuse-test")
    settings = Settings(_env_file=None)

    assert settings.langfuse_secret_key is not None
    for secret in (settings.jwt_secret, settings.openai_api_key, settings.langfuse_secret_key):
        assert secret.get_secret_value() not in repr(settings)


def test_model_can_be_changed_without_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")
    assert Settings(_env_file=None).openai_model == "gpt-4o-mini"

    monkeypatch.delenv("OPENAI_MODEL")
    assert Settings(_env_file=None).openai_model == "gpt-6-luna"


def test_empty_langfuse_keys_mean_no_tracing_but_one_alone_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert Settings(_env_file=None).langfuse_public_key is None  # conftest.py sets ""

    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    with pytest.raises(ValidationError, match="or neither"):
        Settings(_env_file=None)


def test_relative_upload_folder_starts_at_the_repository_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("UPLOAD_DIR")
    assert Settings(_env_file=None).upload_dir == ENV_EXAMPLE.parent / "uploads"

    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path))
    assert Settings(_env_file=None).upload_dir == tmp_path


def test_docker_opens_every_port_only_to_this_machine() -> None:
    """ChromaDB, Redis and llama-server have no login. Without 127.0.0.1, others get in."""
    compose = (ENV_EXAMPLE.parent / "docker-compose.yml").read_text(encoding="utf-8")
    ports = re.findall(r'^\s+- "([^"]*:\d+)"\s*$', compose, flags=re.MULTILINE)

    assert len(ports) == compose.count("ports:") == 6
    assert all(port.startswith("127.0.0.1:") for port in ports)
    assert "network_mode" not in compose


def test_the_local_model_is_off_and_openai_is_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("LOCAL_MODEL_ENABLED", "LOCAL_MODEL_EXPERIMENTAL", "OPENAI_MODEL"):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.local_model_enabled is False
    assert settings.local_model_experimental is False
    assert settings.openai_model == "gpt-6-luna"
    assert settings.local_model_url.host == "127.0.0.1"  # never a public address by default
    assert Settings(_env_file=ENV_EXAMPLE).local_model_enabled is False
    assert Settings(_env_file=ENV_EXAMPLE).local_model_experimental is False


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LOCAL_MODEL_TIMEOUT_SECONDS", "0"),
        ("LOCAL_MODEL_TIMEOUT_SECONDS", "601"),
        ("LOCAL_MODEL_MAX_CONCURRENT", "0"),
        ("LOCAL_MODEL_MAX_CONCURRENT", "9"),
        ("LOCAL_MODEL_NAME", ""),
    ],
)
def test_limits_of_the_local_model_are_checked(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_the_local_model_starts_only_when_asked_for() -> None:
    """`make up` must not need a model file of 1.6 GB."""
    compose = (ENV_EXAMPLE.parent / "docker-compose.yml").read_text(encoding="utf-8")
    llama = compose.split("\n  llama:\n")[1].split("\n  api:\n")[0]

    assert 'profiles: ["local"]' in llama
    assert "./models:/models:ro" in llama
    assert "LOCAL_MODEL_ENABLED: ${LOCAL_MODEL_ENABLED:-false}" in compose
    assert "LOCAL_MODEL_EXPERIMENTAL: ${LOCAL_MODEL_EXPERIMENTAL:-false}" in compose


def test_agent_and_web_search_are_off_and_cheap_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("AGENT_ENABLED", "WEB_SEARCH_ENABLED", "TAVILY_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    for settings in (Settings(_env_file=None), Settings(_env_file=ENV_EXAMPLE)):
        assert (settings.agent_enabled, settings.web_search_enabled) == (False, False)
        assert settings.agent_max_cost_usd == Decimal("0.01")
        assert settings.agent_max_cost_usd < settings.daily_cost_limit_usd
        # The example key is no key, and a copy of .env.example must still start.
        assert settings.tavily_api_key is None
        assert str(settings.tavily_url) == "https://api.tavily.com/"
        assert settings.web_searches_per_user_per_day == 5
        assert settings.web_searches_per_month == 300


@pytest.mark.parametrize(
    ("agent", "key", "problem"),
    [
        ("true", "", "TAVILY_API_KEY"),
        ("true", "tvly-...", "TAVILY_API_KEY"),  # the example value
        ("false", "tvly-real-key", "AGENT_ENABLED"),
    ],
)
def test_web_search_needs_a_real_key_and_the_agent(
    monkeypatch: pytest.MonkeyPatch, agent: str, key: str, problem: str
) -> None:
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("AGENT_ENABLED", agent)
    monkeypatch.setenv("TAVILY_API_KEY", key)

    with pytest.raises(ValidationError, match=problem):
        Settings(_env_file=None)


def test_web_search_can_be_switched_on_and_its_key_is_never_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("AGENT_ENABLED", "true")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-real-key")

    settings = Settings(_env_file=None)

    assert settings.web_search_enabled
    assert settings.tavily_api_key is not None
    assert settings.tavily_api_key.get_secret_value() == "tvly-real-key"
    assert "tvly-real-key" not in repr(settings)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AGENT_MAX_COST_USD", "0"),
        ("WEB_SEARCHES_PER_USER_PER_DAY", "-1"),
        ("WEB_SEARCHES_PER_MONTH", "1001"),  # more than the free plan has
        ("TAVILY_URL", "api.tavily.com"),
    ],
)
def test_limits_of_the_agent_are_checked(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_limit_of_a_run_must_fit_into_the_day_but_only_if_the_agent_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DAILY_COST_LIMIT_USD", "0.005")  # below AGENT_MAX_COST_USD

    assert Settings(_env_file=None).agent_enabled is False  # an old .env still starts

    monkeypatch.setenv("AGENT_ENABLED", "true")
    with pytest.raises(ValidationError, match="AGENT_MAX_COST_USD"):
        Settings(_env_file=None)


def test_one_user_may_have_fifty_documents_unless_the_environment_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MAX_DOCUMENTS_PER_USER", raising=False)
    assert Settings(_env_file=None).max_documents_per_user == 50

    monkeypatch.setenv("MAX_DOCUMENTS_PER_USER", "7")
    assert Settings(_env_file=None).max_documents_per_user == 7


def test_answers_are_cached_for_one_hour_unless_the_environment_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("ENABLED", "TTL_SECONDS", "TIMEOUT_SECONDS"):
        monkeypatch.delenv(f"ANSWER_CACHE_{name}", raising=False)
    settings = Settings(_env_file=None)
    assert (settings.answer_cache_enabled, settings.answer_cache_ttl_seconds) == (True, 3600)
    assert settings.answer_cache_timeout_seconds == 0.5

    monkeypatch.setenv("ANSWER_CACHE_ENABLED", "false")
    monkeypatch.setenv("ANSWER_CACHE_TTL_SECONDS", "600")
    settings = Settings(_env_file=None)
    assert (settings.answer_cache_enabled, settings.answer_cache_ttl_seconds) == (False, 600)


def test_google_login_is_off_by_default_and_the_example_id_is_no_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("GOOGLE_AUTH_ENABLED", "GOOGLE_CLIENT_ID", "GOOGLE_CERTS_URL"):
        monkeypatch.delenv(name, raising=False)

    for settings in (Settings(_env_file=None), Settings(_env_file=ENV_EXAMPLE)):
        assert settings.google_auth_enabled is False
        # A copy of .env.example must still start, and must not have Google login.
        assert settings.google_client_id is None
        assert str(settings.google_certs_url) == "https://www.googleapis.com/oauth2/v3/certs"
        assert settings.google_timeout_seconds == 5
        assert settings.google_nonce_ttl_seconds == 600  # ten minutes
        assert settings.google_nonce_timeout_seconds == 0.5


@pytest.mark.parametrize(
    "client_id",
    ["", "your-client-id.apps.googleusercontent.com"],  # nothing, and the example value
)
def test_google_login_cannot_be_switched_on_without_a_real_client_id(
    monkeypatch: pytest.MonkeyPatch, client_id: str
) -> None:
    monkeypatch.setenv("GOOGLE_AUTH_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", client_id)

    with pytest.raises(ValidationError, match="GOOGLE_AUTH_ENABLED needs a real GOOGLE_CLIENT_ID"):
        Settings(_env_file=None)


def test_google_login_can_be_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_AUTH_ENABLED", "true")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "1234-abc.apps.googleusercontent.com")

    settings = Settings(_env_file=None)

    assert settings.google_auth_enabled
    assert settings.google_client_id == "1234-abc.apps.googleusercontent.com"


def test_client_id_alone_does_not_switch_google_login_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_AUTH_ENABLED", "false")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "1234-abc.apps.googleusercontent.com")

    assert Settings(_env_file=None).google_auth_enabled is False


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("GOOGLE_CLIENT_ID", "1234-abc"),  # not an ID of Google
        ("GOOGLE_CLIENT_ID", " 1234-abc.apps.googleusercontent.com"),  # copied with a space
        ("GOOGLE_CLIENT_ID", "1234-abc.apps.googleusercontent.com.example.com"),
        ("GOOGLE_CERTS_URL", "http://www.googleapis.com/oauth2/v3/certs"),  # keys over HTTP
        ("GOOGLE_CERTS_URL", "www.googleapis.com"),
        ("GOOGLE_NONCE_TTL_SECONDS", "59"),
        ("GOOGLE_NONCE_TTL_SECONDS", "901"),  # a login that waits longer is too old
        ("GOOGLE_NONCE_TIMEOUT_SECONDS", "0"),
        ("GOOGLE_NONCE_TIMEOUT_SECONDS", "6"),
        ("RATE_LIMIT_GOOGLE_NONCE", "many"),
        ("GOOGLE_TIMEOUT_SECONDS", "0"),
        ("GOOGLE_TIMEOUT_SECONDS", "31"),
        ("GOOGLE_AUTH_ENABLED", "maybe"),
    ],
)
def test_google_settings_are_checked(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


def test_docker_passes_the_google_settings_on_and_keeps_them_off() -> None:
    compose = (ENV_EXAMPLE.parent / "docker-compose.yml").read_text(encoding="utf-8")

    assert "GOOGLE_AUTH_ENABLED: ${GOOGLE_AUTH_ENABLED:-false}" in compose
    assert "GOOGLE_CLIENT_ID: ${GOOGLE_CLIENT_ID:-}" in compose


@pytest.mark.parametrize(
    "url",
    [
        "https://keys.example.com/oauth2/v3/certs",  # https, but not Google
        "https://www.googleapis.com.example.com/oauth2/v3/certs",  # only starts like Google
        "https://example.com/www.googleapis.com/oauth2/v3/certs",
        "https://www.googleapis.com@example.com/oauth2/v3/certs",  # Google is the user name
        "https://evil@www.googleapis.com/oauth2/v3/certs",
        "https://www.googleapis.com:8443/oauth2/v3/certs",  # another program on that server
        "https://www.googleapis.com/oauth2/v3/certs?alt=json",
        "https://www.googleapis.com/oauth2/v3/certs/../../evil",
        "https://www.googleapis.com/oauth2/v1/certs",  # keys in a form that we do not read
        "https://www.googleapis.com/",
        "https://accounts.google.com/o/oauth2/v2/auth",  # Google, but not its keys
        "https://169.254.169.254/latest/meta-data",  # an address inside our own network
        "https://localhost/oauth2/v3/certs",
        "file:///etc/passwd",
    ],
)
def test_keys_of_google_are_only_read_from_google(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    """Whoever chooses where the keys come from can sign a token for any account. So the
    app does not start with another address, however much it looks like the right one."""
    monkeypatch.setenv("GOOGLE_CERTS_URL", url)

    with pytest.raises(ValidationError, match="google_certs_url"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.googleapis.com/oauth2/v3/certs",
        "https://www.googleapis.com:443/oauth2/v3/certs",  # the same address, written out
        "HTTPS://WWW.GOOGLEAPIS.COM/oauth2/v3/certs",
    ],
)
def test_address_that_google_publishes_is_accepted(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("GOOGLE_CERTS_URL", url)

    settings = Settings(_env_file=None)

    assert str(settings.google_certs_url) == "https://www.googleapis.com/oauth2/v3/certs"


# --- Secrets as files (production) ---

SECRET_NAMES = ["JWT_SECRET", "OPENAI_API_KEY", "DATABASE_URL", "REDIS_URL"]


def write_secrets(folder: Path, **values: str) -> Path:
    for name, value in values.items():
        (folder / name).write_text(value + "\n", encoding="utf-8")  # editors add a line break
    return folder


def test_secrets_are_read_from_files_named_like_the_variables(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in SECRET_NAMES:
        monkeypatch.delenv(name)
    write_secrets(
        tmp_path,
        jwt_secret="j" * 40,
        openai_api_key="sk-from-a-file",
        database_url="postgresql+asyncpg://u:from-a-file@db.test:5432/name",
        redis_url="redis://:from-a-file@redis.test:6379/0",
        postgres_password="not a setting of the app",  # noqa: S106 - for PostgreSQL: ignored
    )

    settings = Settings(_env_file=None, _secrets_dir=tmp_path)

    assert settings.jwt_secret.get_secret_value() == "j" * 40  # without the line break
    assert settings.openai_api_key.get_secret_value() == "sk-from-a-file"
    assert settings.database_url.password == "from-a-file"  # noqa: S105
    assert settings.redis_url.password == "from-a-file"  # noqa: S105


def test_variable_wins_over_a_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("JWT_SECRET", "e" * 40)
    write_secrets(tmp_path, jwt_secret="f" * 40)

    settings = Settings(_env_file=None, _secrets_dir=tmp_path)

    assert settings.jwt_secret.get_secret_value() == "e" * 40


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_secret_that_is_in_no_file_and_no_variable_stops_the_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    monkeypatch.delenv(name)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None, _secrets_dir=tmp_path)


def test_example_values_are_refused_in_files_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("JWT_SECRET")
    write_secrets(tmp_path, jwt_secret="change-me-to-a-long-random-string")  # noqa: S106

    with pytest.raises(ValidationError, match="example value") as error:
        Settings(_env_file=None, _secrets_dir=tmp_path)
    assert "change-me" not in str(error.value)  # an error never repeats a secret


def test_secrets_folder_is_only_used_if_it_is_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("SECRETS_DIR", raising=False)
    assert secrets_dir() is None  # development: nothing changes

    monkeypatch.setenv("SECRETS_DIR", str(tmp_path))
    assert secrets_dir() == tmp_path

    monkeypatch.setenv("SECRETS_DIR", str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="SECRETS_DIR is not a folder"):
        secrets_dir()


def test_get_settings_hands_the_named_folder_to_the_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, object] = {}

    class Recorder:
        def __init__(self, **given: object) -> None:
            seen.update(given)

    monkeypatch.setenv("SECRETS_DIR", str(tmp_path))
    monkeypatch.setattr(config, "Settings", Recorder)
    get_settings.cache_clear()
    try:
        get_settings()
    finally:
        get_settings.cache_clear()

    assert seen == {"_secrets_dir": tmp_path}
