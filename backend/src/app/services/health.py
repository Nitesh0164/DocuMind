"""Decides whether the application is able to do its work."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from app.core.logging import get_logger
from app.schemas.health import CheckStatus, HealthChecks, HealthResponse

logger = get_logger(__name__)


class HealthProbe(Protocol):
    """What the service needs. HealthRepository fits, and so does a fake in tests."""

    async def ping_database(self) -> None: ...

    async def ping_redis(self) -> None: ...


class HealthService:
    def __init__(self, probe: HealthProbe, timeout_seconds: float = 2.0) -> None:
        self._probe = probe
        # Must stay below the timeout of the Docker health check.
        self._timeout_seconds = timeout_seconds

    async def check(self) -> HealthResponse:
        """Run both checks at the same time and combine them into one report."""
        database, redis = await asyncio.gather(
            self._run("database", self._probe.ping_database),
            self._run("redis", self._probe.ping_redis),
        )
        return HealthResponse(
            status="ok" if database == redis == "ok" else "unavailable",
            checks=HealthChecks(database=database, redis=redis),
        )

    async def _run(self, name: str, ping: Callable[[], Awaitable[None]]) -> CheckStatus:
        try:
            async with asyncio.timeout(self._timeout_seconds):
                await ping()
        except Exception as exc:
            # Any failure means "unavailable". The reason goes to the logs only,
            # because it can contain internal addresses.
            logger.warning("health_check_failed", check=name, error=repr(exc))
            return "unavailable"
        return "ok"
