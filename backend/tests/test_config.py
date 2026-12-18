"""Tests for application settings."""

import re
from pathlib import Path

import pytest
from dotenv import dotenv_values
from pydantic import ValidationError

from app.core.config import Settings, get_settings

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
