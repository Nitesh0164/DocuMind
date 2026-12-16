"""Application settings: the only place that reads environment variables."""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    AnyUrl,
    Field,
    HttpUrl,
    PositiveInt,
    RedisDsn,
    SecretStr,
    UrlConstraints,
    field_validator,
    model_validator,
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

_EXAMPLE_OPENAI_KEY = "sk-..."

# The models we may use. Each one needs a price in app/llm/pricing.py, because the budget
# is small and an unknown price would hide what we spend. Others are refused at startup.
OpenAIModel = Literal["gpt-6-luna", "gpt-4o-mini"]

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

    openai_api_key: SecretStr
    # OpenAI shuts gpt-4o-mini down on 2027-01-14 and names gpt-6-luna as its replacement.
    openai_model: OpenAIModel = "gpt-6-luna"
    # What one user may spend on model calls per day (UTC), in dollars.
    daily_cost_limit_usd: Annotated[Decimal, Field(gt=0)] = Decimal("0.025")

    # Optional. Without both keys nothing is sent to Langfuse.
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: HttpUrl = HttpUrl("https://cloud.langfuse.com")
    # Off by default: prompts contain text from the users' documents.
    langfuse_capture_content: bool = False

    log_level: LogLevel = "INFO"

    @field_validator("jwt_secret")
    @classmethod
    def refuse_example_secret(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value() == _EXAMPLE_JWT_SECRET:
            raise ValueError("JWT_SECRET is still the example value. See .env.example.")
        return value

    @field_validator("openai_api_key")
    @classmethod
    def refuse_example_key(cls, value: SecretStr) -> SecretStr:
        if value.get_secret_value() == _EXAMPLE_OPENAI_KEY:
            raise ValueError("OPENAI_API_KEY is still the example value. See .env.example.")
        return value

    @field_validator("langfuse_public_key", "langfuse_secret_key", mode="before")
    @classmethod
    def treat_empty_as_missing(cls, value: object) -> object:
        """Docker passes a variable that is not set as an empty one."""
        return None if value == "" else value

    @model_validator(mode="after")
    def require_both_langfuse_keys(self) -> Self:
        if (self.langfuse_public_key is None) != (self.langfuse_secret_key is None):
            raise ValueError("Set both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY, or neither.")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the settings, reading the environment only on the first call."""
    return Settings()
