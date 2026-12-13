# Development image for the API and the worker. Phase 10.1 adds the production one.
FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv

# Use the image's Python, and copy packages because the cache is on another disk layer.
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# Run as a normal user. It owns /app so Compose Watch can update files there.
RUN useradd --create-home app && mkdir /app && chown app:app /app
USER app
WORKDIR /app

# Dependencies first: Docker reuses this slow layer until the lockfile changes.
COPY --chown=app:app pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

# Our code last, because it changes most often.
COPY --chown=app:app src ./src
RUN uv sync --locked --no-dev --no-cache

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "src"]
