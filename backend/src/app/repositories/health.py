"""The smallest possible question to each data store: are you there?"""

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


class HealthRepository:
    def __init__(self, engine: AsyncEngine, redis: Redis) -> None:
        self._engine = engine
        self._redis = redis

    async def ping_database(self) -> None:
        """Raise an error if PostgreSQL does not answer."""
        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def ping_redis(self) -> None:
        """Raise an error if Redis does not answer."""
        await self._redis.ping()
