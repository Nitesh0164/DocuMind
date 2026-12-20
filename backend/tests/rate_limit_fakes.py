"""A Redis that counts like the script of the rate limiter, with a clock that a test moves."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, cast

from pydantic import SecretStr
from redis.asyncio import Redis

from app.core.rate_limit import Limit, RateLimiter

SECRET = SecretStr("a-secret-of-the-tests-" + "x" * 32)


class FakeRedis:
    def __init__(self) -> None:
        self.counters: dict[str, tuple[int, float]] = {}  # key -> (count, end in ms)
        self.now_ms = 0.0
        self.calls = 0
        self.problem: Exception | None = None  # raised in place of an answer
        self.hangs = False  # never answers
        self.reply: object = None  # sent in place of the real answer, if not None

    def register_script(self, script: str) -> Callable[..., Awaitable[Any]]:
        assert "INCR" in script
        return self._count

    async def _count(self, keys: list[str], args: list[int]) -> object:
        self.calls += 1
        if self.hangs:
            await asyncio.Event().wait()
        if self.problem is not None:
            raise self.problem
        if self.reply is not None:
            return self.reply
        [key], [window_ms] = keys, args
        count, end = self.counters.get(key, (0, 0.0))
        if end <= self.now_ms:  # Redis has deleted the counter
            count, end = 0, self.now_ms + window_ms
        self.counters[key] = (count + 1, end)
        return [count + 1, int(end - self.now_ms)]

    def later(self, seconds: float) -> None:
        self.now_ms += seconds * 1000


def limiter_with(
    redis: FakeRedis,
    limits: Mapping[str, Limit],
    *,
    timeout: float = 0.5,
    secret: SecretStr = SECRET,
) -> RateLimiter:
    return RateLimiter(cast(Redis, redis), limits, secret=secret, timeout=timeout)
