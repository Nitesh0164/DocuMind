"""Tests for the rate limiter: counting, waiting times, and a Redis that does not answer."""

import asyncio
import time
from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.rate_limit import (
    Limit,
    RateLimitedError,
    RateLimiter,
    RateLimitUnavailableError,
    parse_limit,
)
from tests.conftest import ReadLogs
from tests.rate_limit_fakes import SECRET, FakeRedis, limiter_with

LIMITS = {"chat": Limit(3, 60), "login": Limit(1, 60)}
ANNA = "account:anna@example.com"


@pytest.fixture
def redis() -> FakeRedis:
    return FakeRedis()


@pytest.fixture
def limiter(redis: FakeRedis) -> RateLimiter:
    return limiter_with(redis, LIMITS)


async def hits(limiter: RateLimiter, times: int, rule: str = "chat", client: str = ANNA) -> None:
    for _ in range(times):
        await limiter.hit(rule, client, must_work=True)


@pytest.mark.parametrize(
    ("text", "limit"),
    [("5/60", Limit(5, 60)), ("1/1", Limit(1, 1)), ("100000/86400", Limit(100000, 86400))],
)
def test_limit_is_read_as_times_and_seconds(text: str, limit: Limit) -> None:
    assert parse_limit(text) == limit
    assert parse_limit(limit) is limit


@pytest.mark.parametrize(
    "text",
    ["", "5", "5/", "/60", "5/60/1", "0/60", "5/0", "-5/60", "5/-60", "5.5/60", "5/minute"]
    + ["100001/60", "5/86401", " 5/60", "5 / 60", "٥/٦٠", None, 5],
)
def test_limit_that_is_not_times_and_seconds_is_refused(text: object) -> None:
    with pytest.raises(ValueError, match="limit"):
        parse_limit(text)


async def test_requests_up_to_the_limit_pass_and_the_next_one_is_refused(
    limiter: RateLimiter,
) -> None:
    await hits(limiter, 3)

    with pytest.raises(RateLimitedError) as refused:
        await limiter.hit("chat", ANNA, must_work=True)

    assert refused.value.status_code == 429
    assert refused.value.code == "rate_limited"


@pytest.mark.parametrize(
    ("seconds_later", "retry_after"),
    [(0, 60), (12.3, 48), (59, 1), (59.5, 1), (59.999, 1)],  # rounded up, and never 0
)
async def test_refusal_says_how_long_the_window_still_lasts(
    limiter: RateLimiter, redis: FakeRedis, seconds_later: float, retry_after: int
) -> None:
    await hits(limiter, 3)
    redis.later(seconds_later)

    with pytest.raises(RateLimitedError) as refused:
        await limiter.hit("chat", ANNA, must_work=True)

    assert refused.value.retry_after == retry_after
    assert refused.value.headers == {"Retry-After": str(retry_after)}
    assert str(retry_after) in refused.value.message


def test_message_counts_one_second_correctly() -> None:
    assert RateLimitedError(1).message == "Too many requests. Please try again in 1 second."
    assert RateLimitedError(2).message == "Too many requests. Please try again in 2 seconds."


async def test_refused_requests_do_not_make_the_window_longer(
    limiter: RateLimiter, redis: FakeRedis
) -> None:
    await hits(limiter, 3)
    for _ in range(5):
        redis.later(10)
        with pytest.raises(RateLimitedError):
            await limiter.hit("chat", ANNA, must_work=True)

    redis.later(10)  # 60 seconds after the first request

    await hits(limiter, 3)  # a new window


async def test_fixed_window_lets_twice_the_limit_through_around_its_end(
    limiter: RateLimiter, redis: FakeRedis
) -> None:
    """Not wanted, but known: this is the price of a fixed window. See NOTES.md."""
    await hits(limiter, 1)  # starts the window
    redis.later(59)
    await hits(limiter, 2)  # the rest of it, at its very end
    redis.later(1)

    await hits(limiter, 3)  # and a whole new one: 5 requests in one second


async def test_each_client_and_each_rule_has_its_own_counter(limiter: RateLimiter) -> None:
    await hits(limiter, 3, client="user:1")
    await hits(limiter, 3, client="user:2")
    await hits(limiter, 1, rule="login", client="user:1")

    for rule, client in (("chat", "user:1"), ("chat", "user:2"), ("login", "user:1")):
        with pytest.raises(RateLimitedError):
            await limiter.hit(rule, client, must_work=True)


async def test_window_has_the_length_of_its_rule(redis: FakeRedis) -> None:
    limiter = limiter_with(redis, {"short": Limit(1, 2), "long": Limit(1, 900)})
    await limiter.hit("short", ANNA, must_work=True)
    await limiter.hit("long", ANNA, must_work=True)

    redis.later(2)

    await limiter.hit("short", ANNA, must_work=True)
    with pytest.raises(RateLimitedError) as refused:
        await limiter.hit("long", ANNA, must_work=True)
    assert refused.value.retry_after == 898


async def test_keys_in_redis_do_not_show_who_the_client_is(
    limiter: RateLimiter, redis: FakeRedis
) -> None:
    clients = [ANNA, "ip:203.0.113.77", "user:8f14e45f-ceea-467f-a0e6-b7a1c4d5e6f7"]
    clients.append("eyJhbGciOiJIUzI1NiJ9.secret-token")  # nobody should pass a token, but still
    for client in clients:
        await limiter.hit("chat", client, must_work=True)

    keys = " ".join(redis.counters)
    assert len(redis.counters) == 4
    for hidden in ("anna", "example.com", "203.0.113.77", "8f14e45f", "eyJ", "secret-token"):
        assert hidden not in keys
    assert all(
        key.startswith("rl:chat:") and len(key) == len("rl:chat:") + 32 for key in redis.counters
    )


async def test_key_cannot_be_computed_without_the_secret(redis: FakeRedis) -> None:
    """With a plain hash, anybody could test if an email has a counter."""
    other = FakeRedis()
    await limiter_with(redis, LIMITS).hit("chat", ANNA, must_work=True)
    another_secret = SecretStr("another-secret-" + "y" * 32)
    await limiter_with(other, LIMITS, secret=another_secret).hit("chat", ANNA, must_work=True)

    assert set(redis.counters).isdisjoint(other.counters)
    assert SECRET.get_secret_value() not in " ".join(redis.counters)


@pytest.mark.parametrize(
    "problem",
    [
        RedisConnectionError("Connection refused"),
        RedisTimeoutError("Timeout reading from socket"),
        ResponseError("OOM command not allowed"),
        OSError("Network is unreachable"),
    ],
)
async def test_redis_that_fails_refuses_what_must_be_counted_and_lets_the_rest_pass(
    limiter: RateLimiter, redis: FakeRedis, read_logs: ReadLogs, problem: Exception
) -> None:
    redis.problem = problem

    with pytest.raises(RateLimitUnavailableError) as refused:
        await limiter.hit("chat", ANNA, must_work=True)
    await limiter.hit("chat", ANNA, must_work=False)  # no error

    assert (refused.value.status_code, refused.value.code) == (503, "rate_limit_unavailable")
    assert refused.value.headers is None  # nobody knows when Redis is back
    closed, opened = read_logs()
    assert (closed["event"], closed["rule"], closed["refused"]) == (
        "rate_limit_unavailable",
        "chat",
        True,
    )
    assert (opened["event"], opened["refused"]) == ("rate_limit_unavailable", False)
    assert closed["error"] == type(problem).__name__
    assert "anna" not in str(closed) + str(opened)
    assert problem.args[0] not in str(closed)  # only the kind of the error, not its text


@pytest.mark.parametrize("reply", [[], [4], "OK", [None, None], ["many", "soon"], 7])
async def test_answer_that_is_not_two_numbers_counts_as_a_failure(
    limiter: RateLimiter, redis: FakeRedis, reply: object
) -> None:
    redis.reply = reply

    with pytest.raises(RateLimitUnavailableError):
        await limiter.hit("chat", ANNA, must_work=True)
    await limiter.hit("chat", ANNA, must_work=False)


async def test_redis_that_hangs_is_given_up_after_the_timeout(redis: FakeRedis) -> None:
    limiter = limiter_with(redis, LIMITS, timeout=0.05)
    redis.hangs = True
    started = time.perf_counter()

    with pytest.raises(RateLimitUnavailableError):
        await limiter.hit("chat", ANNA, must_work=True)
    await limiter.hit("chat", ANNA, must_work=False)

    assert time.perf_counter() - started < 1  # two timeouts of 0.05 s, with a wide margin


async def test_refusal_is_logged_without_the_client(
    limiter: RateLimiter, read_logs: ReadLogs
) -> None:
    await hits(limiter, 3)
    with pytest.raises(RateLimitedError):
        await limiter.hit("chat", ANNA, must_work=True)

    [line] = read_logs()
    assert (line["event"], line["rule"], line["retry_after"]) == ("rate_limited", "chat", 60)
    assert "anna" not in str(line)


async def test_rule_without_a_limit_is_a_mistake_in_the_code(limiter: RateLimiter) -> None:
    with pytest.raises(KeyError):
        await limiter.hit("unknown", ANNA, must_work=False)


# From here on: the real client of Redis, and no Redis behind it. No Docker is needed.


@pytest.fixture
async def silent_server() -> AsyncIterator[int]:
    """A server that accepts a connection and never answers. Gives its port."""
    connections: list[asyncio.StreamWriter] = []

    async def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connections.append(writer)

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        for writer in connections:
            writer.close()
        server.close()
        await server.wait_closed()


async def test_other_requests_go_on_while_one_waits_for_redis(silent_server: int) -> None:
    """The reason for this limiter: slowapi would stop the whole event loop here."""
    client = Redis.from_url(f"redis://127.0.0.1:{silent_server}/0")
    limiter = RateLimiter(client, LIMITS, secret=SECRET, timeout=0.3)
    turns = 0

    async def other_work() -> None:
        nonlocal turns
        while True:
            await asyncio.sleep(0.01)
            turns += 1

    worker = asyncio.create_task(other_work())
    started = time.perf_counter()
    try:
        with pytest.raises(RateLimitUnavailableError):
            await limiter.hit("chat", ANNA, must_work=True)
        waited = time.perf_counter() - started
    finally:
        worker.cancel()
        await client.aclose()

    assert 0.25 <= waited < 2  # it waited for the timeout, and not much longer
    assert turns >= 5  # the loop was free: about 30 turns fit into 0.3 s


async def test_redis_that_is_not_there_is_a_failure_and_not_a_crash() -> None:
    client = Redis.from_url("redis://127.0.0.1:1/0")  # nothing listens on port 1
    limiter = RateLimiter(client, LIMITS, secret=SECRET, timeout=0.5)
    try:
        with pytest.raises(RateLimitUnavailableError):
            await limiter.hit("chat", ANNA, must_work=True)
        await limiter.hit("chat", ANNA, must_work=False)
    finally:
        await client.aclose()
