"""Redis client."""

from arq.connections import ArqRedis

from app.core.config import Settings


def create_redis(settings: Settings) -> ArqRedis:
    """Create the client. Nothing connects until the first command.

    ArqRedis is the normal client plus enqueue_job().
    """
    client: ArqRedis = ArqRedis.from_url(str(settings.redis_url))
    return client
