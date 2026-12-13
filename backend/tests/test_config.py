"""Tests for application settings."""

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


@pytest.mark.parametrize("name", ["REDIS_URL", "DATABASE_URL", "JWT_SECRET"])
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

    # Only the file counts, except for JWT_SECRET: its example value must be refused.
    for name in names - {"JWT_SECRET"}:
        monkeypatch.delenv(name, raising=False)
    Settings(_env_file=ENV_EXAMPLE)  # raises an error if a value is invalid

    monkeypatch.delenv("JWT_SECRET")
    with pytest.raises(ValidationError, match="still the example value"):
        Settings(_env_file=ENV_EXAMPLE)


def test_jwt_secret_is_not_printed() -> None:
    settings = Settings(_env_file=None)

    assert settings.jwt_secret.get_secret_value() not in repr(settings)
