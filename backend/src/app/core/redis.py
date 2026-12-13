"""Redis client."""

from redis.asyncio import Redis

from app.core.config import Settings


def create_redis(settings: Settings) -> Redis:
    """Create the client. Nothing connects until the first command."""
    client: Redis = Redis.from_url(str(settings.redis_url))
    return client
