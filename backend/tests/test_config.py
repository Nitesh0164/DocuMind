"""Tests for application settings."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


def test_addresses_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://example.test:6380/2")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db.test:5433/name")

    settings = Settings(_env_file=None)

    assert settings.redis_url.host == "example.test"
    assert settings.redis_url.port == 6380
    assert settings.database_url.host == "db.test"
    assert settings.database_url.port == 5433


@pytest.mark.parametrize("name", ["REDIS_URL", "DATABASE_URL"])
def test_missing_address_is_rejected(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.delenv(name)

    with pytest.raises(ValidationError, match=name.lower()):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("REDIS_URL", "http://example.test"),
        ("DATABASE_URL", "postgresql://u:p@db.test/name"),  # would pick a blocking driver
        ("LOG_LEVEL", "LOUD"),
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
