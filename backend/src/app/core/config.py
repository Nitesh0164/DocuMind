"""Application settings: the only place that reads environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AnyUrl,
    Field,
    PositiveInt,
    RedisDsn,
    SecretStr,
    UrlConstraints,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/app/core/config.py -> four folders up from this one is the repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]

# "+asyncpg" picks the async driver. A plain postgresql:// address would pick a
# blocking driver that is not installed, so it is refused at startup.
AsyncPostgresUrl = Annotated[
    AnyUrl, UrlConstraints(allowed_schemes=["postgresql+asyncpg"], host_required=True)
]

# The value in .env.example. Everyone can read it, so it must never sign real tokens.
_EXAMPLE_JWT_SECRET = "change-me-to-a-long-random-string"  # noqa: S105

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class Settings(BaseSettings):
    """Typed settings, checked once at startup.

    Values come from real environment variables first (how Docker passes them),
    then from the .env file in the repository root (how `make dev` gets them).
    """

    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        # .env also holds keys for later phases that are not declared here yet.
        extra="ignore",
        # Error messages must not repeat the value: addresses contain passwords.
        hide_input_in_errors=True,
    )

    # No defaults: a missing value should stop the app with a clear error.
    database_url: AsyncPostgresUrl
    redis_url: RedisDsn
    # Signs the tokens. Whoever knows it can log in as anyone.
    jwt_secret: Annotated[SecretStr, Field(min_length=32)]

    access_token_minutes: PositiveInt = 15
    refresh_token_days: PositiveInt = 7

    log_level: LogLevel = "INFO"

    @field_validator("jwt_secret")
    @classmethod
    def refuse_example_secret(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value() == _EXAMPLE_JWT_SECRET:
            raise ValueError("JWT_SECRET is still the example value. See .env.example.")
        return value


@lru_cache
def get_settings() -> Settings:
    """Return the settings, reading the environment only on the first call."""
    return Settings()
