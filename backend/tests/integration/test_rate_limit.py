"""The rate limiter with the real Redis: here the Lua script itself runs.

Uses database 1 of the Docker Redis, and keys with a prefix of this test run only. The app
uses database 0.
"""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.core.rate_limit import Limit, RateLimitedError, RateLimiter
from tests.integration.conftest import REDIS_URL
from tests.rate_limit_fakes import SECRET

pytestmark = pytest.mark.integration

LIMITS = {"chat": Limit(5, 60), "login": Limit(2, 900)}
ANNA = "account:anna@example.com"


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(REDIS_URL.removesuffix("/0") + "/1")
    yield client
    await client.aclose()


@pytest.fixture
async def prefix(redis: Redis) -> AsyncIterator[str]:
    """A name that only this test uses. Its keys are deleted afterwards."""
    prefix = f"test-rl-{uuid4().hex}"
    yield prefix
    keys = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
    if keys:
        await redis.delete(*keys)


@pytest.fixture
def limiter(redis: Redis, prefix: str) -> RateLimiter:
    return RateLimiter(redis, LIMITS, secret=SECRET, timeout=2, prefix=prefix)


async def keys_of(redis: Redis, prefix: str) -> list[str]:
    return [key.decode() async for key in redis.scan_iter(match=f"{prefix}:*")]


async def passes(limiter: RateLimiter, rule: str = "chat", client: str = ANNA) -> bool:
    try:
        await limiter.hit(rule, client, must_work=True)
    except RateLimitedError:
        return False
    return True


async def test_of_many_requests_at_the_same_moment_exactly_the_limit_passes(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    """With "read the count, then add one" as two commands, more than 5 would pass."""
    results = await asyncio.gather(*(passes(limiter) for _ in range(50)))

    assert sum(results) == 5
    [key] = await keys_of(redis, prefix)
    assert int(await redis.get(key)) == 50  # every request was counted, none was lost


async def test_two_limiters_share_the_counters_as_two_api_processes_would(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    second = RateLimiter(redis, LIMITS, secret=SECRET, timeout=2, prefix=prefix)

    results = await asyncio.gather(*(passes(one) for one in (limiter, second) * 10))

    assert sum(results) == 5


async def test_counter_ends_with_its_window(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    await limiter.hit("chat", ANNA, must_work=True)
    await limiter.hit("login", ANNA, must_work=True)

    ends = {key.split(":")[1]: await redis.pttl(key) for key in await keys_of(redis, prefix)}

    # In milliseconds. Never -1, which would be a counter that stays for ever.
    assert 59_000 < ends["chat"] <= 60_000
    assert 899_000 < ends["login"] <= 900_000


async def test_later_requests_do_not_move_the_end_of_the_window(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    await limiter.hit("chat", ANNA, must_work=True)
    [key] = await keys_of(redis, prefix)
    await redis.pexpire(key, 30_000)  # as if half of the window had passed

    for _ in range(6):
        await passes(limiter)

    assert await redis.pttl(key) <= 30_000


async def test_refusal_tells_the_real_time_until_the_window_ends(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    for _ in range(5):
        await limiter.hit("chat", ANNA, must_work=True)
    [key] = await keys_of(redis, prefix)
    await redis.pexpire(key, 12_300)

    with pytest.raises(RateLimitedError) as refused:
        await limiter.hit("chat", ANNA, must_work=True)

    assert refused.value.retry_after == 13  # 12.3 seconds or a little less, rounded up


async def test_after_the_window_the_client_may_come_again(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    for _ in range(5):
        await limiter.hit("chat", ANNA, must_work=True)
    assert not await passes(limiter)
    [key] = await keys_of(redis, prefix)

    # What Redis does at the end of the window. That every counter has an end is tested above.
    await redis.delete(key)

    assert await passes(limiter)
    assert int(await redis.get(key)) == 1  # a new window, counted from one


async def test_counter_without_an_end_gets_one(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    """It cannot happen with the script. If it ever does, the client is not locked out for ever."""
    await limiter.hit("chat", ANNA, must_work=True)
    [key] = await keys_of(redis, prefix)
    await redis.persist(key)
    assert await redis.pttl(key) == -1

    await limiter.hit("chat", ANNA, must_work=True)

    assert 59_000 < await redis.pttl(key) <= 60_000


async def test_real_keys_show_no_email_and_no_address(
    limiter: RateLimiter, redis: Redis, prefix: str
) -> None:
    await limiter.hit("login", ANNA, must_work=True)
    await limiter.hit("chat", "ip:203.0.113.77", must_work=True)

    keys = await keys_of(redis, prefix)

    assert len(keys) == 2
    assert "anna" not in str(keys) and "203.0.113" not in str(keys)
    assert sorted(key.split(":")[1] for key in keys) == ["chat", "login"]
