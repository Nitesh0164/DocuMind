"""Tests for application settings."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


def test_redis_url_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "redis://example.test:6380/2")

    settings = Settings(_env_file=None)

    assert settings.redis_url.host == "example.test"
    assert settings.redis_url.port == 6380


def test_missing_redis_url_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDIS_URL")

    with pytest.raises(ValidationError, match="redis_url"):
        Settings(_env_file=None)


def test_invalid_redis_url_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDIS_URL", "http://example.test")

    with pytest.raises(ValidationError, match="redis_url"):
        Settings(_env_file=None)


def test_settings_are_loaded_once() -> None:
    assert get_settings() is get_settings()
