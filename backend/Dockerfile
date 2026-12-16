# Development image for the API and the worker. Phase 10.1 adds the production one.
FROM python:3.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv

# Use the image's Python, and copy packages because the cache is on another disk layer.
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# ffprobe, which is part of ffmpeg, checks uploaded videos.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Run as a normal user. It owns /app so Compose Watch can update files there. A new Docker
# volume takes over the owner of the folder it is mounted on, hence /app/uploads.
RUN useradd --create-home app && mkdir -p /app/uploads && chown -R app:app /app
USER app
WORKDIR /app

# Compile packages now. The program that reads PDFs starts anew for each file and must not
# lose time with that.
ENV UV_COMPILE_BYTECODE=1

# Dependencies first: Docker reuses this slow layer until the lockfile changes.
COPY --chown=app:app pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

# Our code last, because it changes most often.
COPY --chown=app:app src ./src
RUN uv sync --locked --no-dev --no-cache

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "src"]
