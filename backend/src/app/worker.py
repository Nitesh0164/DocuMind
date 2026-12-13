"""Background worker. Start it with `arq app.worker.WorkerSettings`."""

from typing import Any, ClassVar

from arq.connections import RedisSettings
from arq.typing import WorkerCoroutine

from app.core.config import get_settings


async def ping(ctx: dict[Any, Any]) -> str:
    """Prove that jobs travel through Redis and get executed.

    arq passes `ctx` to every job. It holds shared resources and job details.
    """
    return "pong"


class WorkerSettings:
    """Read by the arq command line: which jobs exist and where Redis is."""

    functions: ClassVar[list[WorkerCoroutine]] = [ping]
    redis_settings = RedisSettings.from_dsn(str(get_settings().redis_url))
    # Seconds between heartbeats in Redis. `arq --check` fails once they stop.
    health_check_interval = 15
