"""Background worker. docker-compose.yml has the command that starts it."""

from typing import Any, ClassVar

from arq.connections import RedisSettings
from arq.typing import WorkerCoroutine
from structlog.contextvars import bind_contextvars

from app.core.config import get_settings
from app.core.logging import build_log_config, configure_logging

configure_logging(get_settings().log_level)

# arq replaces the logging setup after importing this file, so it must be told to use
# ours: `arq app.worker.WorkerSettings --custom-log-dict app.worker.LOG_CONFIG`.
LOG_CONFIG = build_log_config(get_settings().log_level)


async def ping(ctx: dict[Any, Any]) -> str:
    """Prove that jobs travel through Redis and get executed.

    arq passes `ctx` to every job. It holds shared resources and job details.
    """
    return "pong"


async def bind_job_id(ctx: dict[Any, Any]) -> None:
    """Put the job's ID on every log line of that job.

    arq runs each job in its own task, so IDs of parallel jobs cannot mix.
    """
    bind_contextvars(job_id=ctx["job_id"])


class WorkerSettings:
    """Read by the arq command line: which jobs exist and where Redis is."""

    functions: ClassVar[list[WorkerCoroutine]] = [ping]
    on_job_start = bind_job_id
    redis_settings = RedisSettings.from_dsn(str(get_settings().redis_url))
    # Seconds between heartbeats in Redis. `arq --check` fails once they stop.
    health_check_interval = 15
