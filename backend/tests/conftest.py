"""Shared test setup. pytest loads this file before any test module."""

import json
import logging
import os
import tempfile
from collections.abc import Callable, Iterator
from io import StringIO
from typing import Any

import pytest

# The app reads settings on import, so these must be set first. Real environment
# variables beat the .env file, so tests never use the developer's own values.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://user:secret@postgres.test:5432/documind"
os.environ["REDIS_URL"] = "redis://redis.test:6379/0"
os.environ["LOG_LEVEL"] = "INFO"
os.environ["JWT_SECRET"] = "only-for-tests-" + "x" * 32
os.environ["OPENAI_API_KEY"] = "sk-only-for-tests"
os.environ["OPENAI_MODEL"] = "gpt-6-luna"
os.environ["UPLOAD_DIR"] = os.path.join(tempfile.gettempdir(), "documind-tests-never-used")
os.environ["CHROMA_URL"] = "http://chroma.test:8000"
os.environ["LANGFUSE_PUBLIC_KEY"] = ""  # no tracing
os.environ["LANGFUSE_SECRET_KEY"] = ""
os.environ["LANGFUSE_CAPTURE_CONTENT"] = "false"
os.environ["AGENT_ENABLED"] = "false"
os.environ["WEB_SEARCH_ENABLED"] = "false"
os.environ["TAVILY_API_KEY"] = ""  # no test may ever reach the real service
os.environ["GOOGLE_AUTH_ENABLED"] = "false"
os.environ["GOOGLE_CLIENT_ID"] = ""  # a test that needs one makes its own
# Off: there is no Redis in most tests. A test of the limits passes its own limiter.
os.environ["RATE_LIMIT_ENABLED"] = "false"

from app.core.logging import configure_logging  # noqa: E402

ReadLogs = Callable[[], list[dict[str, Any]]]


@pytest.fixture
def read_logs() -> Iterator[ReadLogs]:
    """Capture log output. Calling the result parses every line as JSON."""
    root = logging.getLogger()
    previous_handlers, previous_level = root.handlers[:], root.level
    configure_logging("INFO")
    output = StringIO()
    handler = root.handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    handler.setStream(output)

    yield lambda: [json.loads(line) for line in output.getvalue().splitlines()]

    root.handlers[:] = previous_handlers
    root.setLevel(previous_level)
