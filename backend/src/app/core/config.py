"""Application settings: the only place that reads environment variables."""

import os
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    AnyUrl,
    Field,
    HttpUrl,
    PlainValidator,
    PositiveInt,
    RedisDsn,
    SecretStr,
    UrlConstraints,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.core.rate_limit import Limit, parse_limit

# backend/src/app/core/config.py -> four folders up from this one is the repo root.
_REPO_ROOT = Path(__file__).resolve().parents[4]

# "+asyncpg" picks the async driver. A plain postgresql:// address would pick a
# blocking driver that is not installed, so it is refused at startup.
AsyncPostgresUrl = Annotated[
    AnyUrl, UrlConstraints(allowed_schemes=["postgresql+asyncpg"], host_required=True)
]

# Names a folder with one file per secret. The name of a file is the name of the variable
# in small letters, and its content is the value: <folder>/jwt_secret. Docker Compose puts
# its secrets into /run/secrets like this. Not set: no file is read, as in development.
_SECRETS_DIR_VARIABLE = "SECRETS_DIR"

# The value in .env.example. Everyone can read it, so it must never sign real tokens.
_EXAMPLE_JWT_SECRET = "change-me-to-a-long-random-string"  # noqa: S105

_EXAMPLE_OPENAI_KEY = "sk-..."
_EXAMPLE_TAVILY_KEY = "tvly-..."
_EXAMPLE_GOOGLE_CLIENT_ID = "your-client-id.apps.googleusercontent.com"
# Every client ID of Google for a web page ends like this.
_GOOGLE_CLIENT_ID_END = ".apps.googleusercontent.com"
# The only addresses from which the keys of Google are ever read. Whoever can make the app
# read keys from another place can sign a token for any account. So "any https address" is
# not enough: a wrong value must stop the app at startup. This is the address that Google
# names as "jwks_uri" in https://accounts.google.com/.well-known/openid-configuration.
_GOOGLE_CERTS_URLS = frozenset({"https://www.googleapis.com/oauth2/v3/certs"})

# The models we may use. Each one needs a price in app/llm/pricing.py, because the budget
# is small and an unknown price would hide what we spend. Others are refused at startup.
OpenAIModel = Literal["gpt-6-luna", "gpt-4o-mini"]
OpenAIEmbeddingModel = Literal["text-embedding-3-small"]
OpenAITranscriptionModel = Literal["gpt-transcribe"]

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]

_DEFAULT_PORTS = {"http": 80, "https": 443}


def check_origin(origin: str) -> str:
    """Return the origin as a browser sends it, or raise ValueError.

    An origin is a scheme, a host and maybe a port: "https://app.example.com". The CORS
    check compares text, so anything else would never match, or match too much.
    """
    if "*" in origin:
        # With "*", every website could call the API from the browser of a visitor.
        raise ValueError('"*" is not allowed in CORS_ORIGINS: name each origin')
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError:
        raise ValueError("An origin in CORS_ORIGINS is not a valid address") from None
    if parts.scheme not in _DEFAULT_PORTS or not parts.hostname:
        raise ValueError("An origin in CORS_ORIGINS must start with http:// or https://")
    if parts.path or parts.query or parts.fragment or parts.username or parts.password:
        raise ValueError("An origin in CORS_ORIGINS has no path, no login and no slash at the end")
    if port == _DEFAULT_PORTS[parts.scheme]:
        raise ValueError("Leave the default port out of an origin: browsers do not send it")
    return origin.lower()


# In the environment: "5/60". In the code: Limit(5, 60).
# NoDecode: without it, pydantic-settings reads the value of such a type as JSON first.
RateLimit = Annotated[Limit, NoDecode, PlainValidator(parse_limit)]


class Settings(BaseSettings):
    """Typed settings, checked once at startup.

    Values come from real environment variables first (how Docker passes them),
    then from the .env file in the repository root (how `make dev` gets them),
    then from the files in SECRETS_DIR (how production gets its secrets).
    """

    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        # .env also holds keys for later phases that are not declared here yet.
        extra="ignore",
        # Error messages must not repeat the value: addresses contain passwords.
        hide_input_in_errors=True,
        validate_default=True,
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
    # What all users together may spend per day (UTC), in dollars. Not set: no such limit,
    # only the one above for each user. A public demo sets it, because its owner pays.
    daily_cost_limit_total_usd: Annotated[Decimal, Field(gt=0)] | None = None

    # False: nobody can make an account, neither with a password nor with Google. The
    # owner makes the accounts then: `python -m app.manage create-account`.
    registration_enabled: bool = True

    # Optional. Without both keys nothing is sent to Langfuse.
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_host: HttpUrl = HttpUrl("https://cloud.langfuse.com")
    # Off by default: prompts contain text from the users' documents.
    langfuse_capture_content: bool = False

    # Where uploaded files are kept. A relative path starts at the repository root.
    upload_dir: Path = Path("uploads")
    max_upload_mb: PositiveInt = 20
    max_video_seconds: PositiveInt = 180
    max_pdf_pages: PositiveInt = 500
    # How many documents one user may have, whatever their status. Who has more than this
    # keeps them all, but cannot add new ones.
    max_documents_per_user: PositiveInt = 50

    # The vector database. It has no login, so it must never be reachable from outside.
    chroma_url: HttpUrl = HttpUrl("http://127.0.0.1:8001")

    # The fine-tuned model on this computer, in llama-server. Off: users can only choose it
    # after it has passed the quality gate of the evals. OpenAI stays the default either way.
    local_model_enabled: bool = False
    # For developers, while the model has not passed the gate: only admins can choose it, and
    # it is marked as experimental. It changes nothing for other users and nothing at the gate.
    local_model_experimental: bool = False
    # Like Chroma, llama-server has no login and must never be reachable from outside.
    local_model_url: HttpUrl = HttpUrl("http://127.0.0.1:8081")
    # The name in usage rows and next to an answer. llama-server itself ignores it.
    local_model_name: Annotated[str, Field(min_length=1, max_length=100)] = (
        "documind-qwen2.5-1.5b-q8_0"
    )
    # For the first text, and again for the rest of the answer. A CPU needs a while to read
    # five passages.
    local_model_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 120
    # How many answers the local model may write at the same time.
    local_model_max_concurrent: Annotated[int, Field(ge=1, le=8)] = 1

    # The agent (Phase 8): the model may use tools to answer. Off: the chat works as before.
    agent_enabled: bool = False
    # The most that one run of the agent may cost, in dollars. Money that is only reserved
    # counts too. The daily limit above stays in force as well.
    agent_max_cost_usd: Annotated[Decimal, Field(gt=0)] = Decimal("0.01")
    # Web search for the agent. It sends words of the user's question to Tavily, another
    # company. So it is off by default, and the user must also allow it for each question.
    web_search_enabled: bool = False
    tavily_api_key: SecretStr | None = None
    tavily_url: HttpUrl = HttpUrl("https://api.tavily.com")
    # Tavily gives 1,000 free searches per month. These two keep us far below that.
    web_searches_per_user_per_day: Annotated[int, Field(ge=0, le=100)] = 5
    web_searches_per_month: Annotated[int, Field(ge=0, le=1000)] = 300

    # "Continue with Google" on the login and registration pages. Off: only email and
    # password, as before. It costs nothing and needs no secret: the client ID is public.
    google_auth_enabled: bool = False
    # From the Google Cloud Console. A token of Google is only accepted if it was made for
    # this ID, so a token for another web site cannot be used here.
    google_client_id: str | None = None
    # Where Google publishes the public keys that check the signature of its tokens.
    google_certs_url: HttpUrl = HttpUrl("https://www.googleapis.com/oauth2/v3/certs")
    # How long we wait for these keys. They are fetched rarely and then remembered.
    google_timeout_seconds: Annotated[float, Field(gt=0, le=30)] = 5
    # How long a login with Google may take from the open page to the click, in seconds.
    # After that the nonce in Redis is gone, and the page must ask for a new one.
    google_nonce_ttl_seconds: Annotated[int, Field(ge=60, le=900)] = 600
    # How long a login with Google waits for Redis, in seconds. After that: 503.
    google_nonce_timeout_seconds: Annotated[float, Field(gt=0, le=5)] = 0.5

    log_level: LogLevel = "INFO"

    # Web pages of these origins may call the API from a browser (CORS). Several are
    # separated by commas. Empty: only pages of the API's own origin, which is enough
    # while the frontend reaches the API through its own server. "*" is refused.
    cors_origins: Annotated[tuple[str, ...], NoDecode] = ()
    # true: tell browsers to use only HTTPS for this host, for one year. Only for a real
    # deployment with HTTPS. With plain HTTP, as in development, browsers ignore it.
    hsts_enabled: bool = False
    # false: no page of the API docs and no openapi.json. For a public deployment.
    api_docs_enabled: bool = True

    # Answers of the normal chat are remembered in Redis. The same question of the same
    # user about the same documents then gets the saved answer, without asking a model.
    answer_cache_enabled: bool = True
    # How long an answer is remembered. At most one day.
    answer_cache_ttl_seconds: Annotated[int, Field(ge=1, le=86_400)] = 3600
    # How long the cache waits for Redis before it gives up and the model is asked.
    answer_cache_timeout_seconds: Annotated[float, Field(gt=0, le=5)] = 0.5

    # How often one client may call the API. Written as "times/seconds": "5/60" is 5 times
    # in 60 seconds. false switches all of these limits off, which is only for tests.
    rate_limit_enabled: bool = True
    rate_limit_login_ip: RateLimit = Limit(5, 60)  # logins from one address
    rate_limit_login_account: RateLimit = Limit(10, 900)  # logins to one account
    rate_limit_register: RateLimit = Limit(3, 3600)  # new accounts from one address
    rate_limit_google_nonce: RateLimit = Limit(30, 60)  # starts of a Google login, one address
    rate_limit_chat: RateLimit = Limit(20, 60)  # questions of one user
    rate_limit_upload: RateLimit = Limit(10, 3600)  # uploads of one user
    rate_limit_document_delete: RateLimit = Limit(30, 60)  # deleted documents of one user
    rate_limit_general: RateLimit = Limit(120, 60)  # everything else of one user
    # How long a request waits for the counter in Redis, in seconds.
    rate_limit_timeout_seconds: Annotated[float, Field(gt=0, le=5)] = 0.5

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @field_validator("upload_dir")
    @classmethod
    def start_at_repository_root(cls, value: Path) -> Path:
        """Otherwise the folder would depend on where the app was started."""
        return _REPO_ROOT / value  # an absolute path stays as it is

    @field_validator("cors_origins", mode="before")
    @classmethod
    def read_origins(cls, value: object) -> tuple[str, ...]:
        """Read "https://a.example,https://b.example". Each must be exactly an origin."""
        parts = value.split(",") if isinstance(value, str) else value
        if not isinstance(parts, list | tuple):
            raise ValueError("CORS_ORIGINS is a list of origins, separated by commas")
        return tuple(check_origin(str(part).strip()) for part in parts if str(part).strip())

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

    @field_validator(
        "langfuse_public_key",
        "langfuse_secret_key",
        "tavily_api_key",
        "google_client_id",
        "daily_cost_limit_total_usd",
        mode="before",
    )
    @classmethod
    def treat_empty_as_missing(cls, value: object) -> object:
        """Docker passes a variable that is not set as an empty one."""
        return None if value == "" else value

    @field_validator("tavily_api_key")
    @classmethod
    def treat_example_key_as_missing(cls, value: SecretStr | None) -> SecretStr | None:
        """The key is optional, so a copy of .env.example must still start."""
        if value is not None and value.get_secret_value() == _EXAMPLE_TAVILY_KEY:
            return None
        return value

    @field_validator("google_client_id")
    @classmethod
    def check_google_client_id(cls, value: str | None) -> str | None:
        """The ID is optional, so a copy of .env.example must still start."""
        if value is None or value == _EXAMPLE_GOOGLE_CLIENT_ID:
            return None
        if value != value.strip() or not value.endswith(_GOOGLE_CLIENT_ID_END):
            raise ValueError(f"GOOGLE_CLIENT_ID must end with {_GOOGLE_CLIENT_ID_END}")
        return value

    @field_validator("google_certs_url")
    @classmethod
    def allow_only_google_for_its_keys(cls, value: HttpUrl) -> HttpUrl:
        # Compared as a whole text. So another server, another path, a port, a name before
        # an @ and plain HTTP are all refused, and not only the ones we thought of.
        if str(value) not in _GOOGLE_CERTS_URLS:
            allowed = " or ".join(sorted(_GOOGLE_CERTS_URLS))
            raise ValueError(f"GOOGLE_CERTS_URL must be exactly {allowed}")
        return value

    @model_validator(mode="after")
    def require_client_id_for_google(self) -> Self:
        if self.google_auth_enabled and self.google_client_id is None:
            raise ValueError("GOOGLE_AUTH_ENABLED needs a real GOOGLE_CLIENT_ID.")
        return self

    @model_validator(mode="after")
    def require_key_for_web_search(self) -> Self:
        if self.web_search_enabled and self.tavily_api_key is None:
            raise ValueError("WEB_SEARCH_ENABLED needs a real TAVILY_API_KEY.")
        if self.web_search_enabled and not self.agent_enabled:
            raise ValueError("WEB_SEARCH_ENABLED needs AGENT_ENABLED: only the agent searches.")
        return self

    @model_validator(mode="after")
    def require_room_for_one_run_per_day(self) -> Self:
        # Only with the agent on: an old .env with a small daily limit must still start.
        if self.agent_enabled and self.agent_max_cost_usd > self.daily_cost_limit_usd:
            raise ValueError("AGENT_MAX_COST_USD must not be above DAILY_COST_LIMIT_USD.")
        return self

    @model_validator(mode="after")
    def require_both_langfuse_keys(self) -> Self:
        if (self.langfuse_public_key is None) != (self.langfuse_secret_key is None):
            raise ValueError("Set both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY, or neither.")
        return self


def secrets_dir() -> Path | None:
    """The folder that SECRETS_DIR names, or None if it is not set.

    A value in a file never shows up in `docker inspect` or in the environment of a
    program that we start. A folder that is named but missing stops the app: starting
    without the secrets that somebody meant to give would only fail later, and less clearly.
    """
    name = os.environ.get(_SECRETS_DIR_VARIABLE, "").strip()
    if not name:
        return None
    folder = Path(name)
    if not folder.is_dir():
        raise ValueError(f"{_SECRETS_DIR_VARIABLE} is not a folder: {folder}")
    return folder


@lru_cache
def get_settings() -> Settings:
    """Return the settings, reading the environment only on the first call."""
    return Settings(_secrets_dir=secrets_dir())
