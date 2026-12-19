"""Limits how often one client may do something. The counters are in Redis.

A fixed window: the first request starts a window, and every request in it counts. When the
window ends, Redis deletes the counter and the next request starts a new one. This is simple
and cheap, but not exact: a client can use up one window at its end and the next one at its
start, so for a short time up to twice the limit gets through.
"""

import asyncio
import hashlib
import hmac
import math
from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus

from pydantic import SecretStr
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.exceptions import AppError
from app.core.logging import get_logger

logger = get_logger(__name__)

# KEYS[1] is the counter. ARGV[1] is the length of a window in milliseconds.
# Redis runs a script as one step: no other command can come between INCR and PEXPIRE.
# So two requests at the same moment can never both read the same count, and a counter
# can never stay without an end. Returns the count, and the milliseconds until the end.
_COUNT = """
local count = redis.call('INCR', KEYS[1])
local left = redis.call('PTTL', KEYS[1])
if left < 0 then
  redis.call('PEXPIRE', KEYS[1], ARGV[1])
  left = tonumber(ARGV[1])
end
return {count, left}
"""

_MAX_TIMES = 100_000
_MAX_SECONDS = 24 * 60 * 60


class RateLimitedError(AppError):
    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "rate_limited"

    def __init__(self, retry_after: int) -> None:
        unit = "second" if retry_after == 1 else "seconds"
        super().__init__(f"Too many requests. Please try again in {retry_after} {unit}.")
        self.retry_after = retry_after
        self.headers = {"Retry-After": str(retry_after)}


class RateLimitUnavailableError(AppError):
    """We cannot count, so we cannot know if this request is one too many."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "rate_limit_unavailable"

    def __init__(self) -> None:
        super().__init__("DocuMind is not available right now. Please try again in a moment.")


@dataclass(frozen=True)
class Limit:
    """At most `times` requests in a window of `seconds`."""

    times: int
    seconds: int

    def __post_init__(self) -> None:
        if not (1 <= self.times <= _MAX_TIMES and 1 <= self.seconds <= _MAX_SECONDS):
            raise ValueError(f"A limit is 1 to {_MAX_TIMES} times in 1 to {_MAX_SECONDS} seconds")


def parse_limit(value: object) -> Limit:
    """Read "5/60": 5 times in 60 seconds. Raises ValueError."""
    if isinstance(value, Limit):
        return value
    times, slash, seconds = str(value).partition("/")
    if not (slash and times.isascii() and times.isdecimal()):
        raise ValueError('Write a limit as "times/seconds", for example "5/60"')
    if not (seconds.isascii() and seconds.isdecimal()):
        raise ValueError('Write a limit as "times/seconds", for example "5/60"')
    return Limit(int(times), int(seconds))


class RateLimiter:
    """Counts requests in Redis and stops the ones over a limit."""

    def __init__(
        self,
        redis: Redis,
        limits: Mapping[str, Limit],
        *,
        secret: SecretStr,
        timeout: float,
        prefix: str = "rl",
    ) -> None:
        """`limits` has one limit for each rule name. `timeout` is in seconds."""
        self._count = redis.register_script(_COUNT)  # sends nothing yet
        self._limits = dict(limits)
        # A key of its own, made from the secret of the app. See _key().
        self._hash_key = hashlib.sha256(
            b"rate-limit:" + secret.get_secret_value().encode()
        ).digest()
        self._timeout = timeout
        self._prefix = prefix

    def _key(self, rule: str, client: str) -> str:
        """The name of a counter. It never shows who the client is.

        `client` can be an email or an address. A plain SHA-256 of an email could be found by
        hashing a list of emails. HMAC mixes in a secret, so that needs the secret as well.
        """
        digest = hmac.new(self._hash_key, client.encode(), hashlib.sha256).hexdigest()
        return f"{self._prefix}:{rule}:{digest[:32]}"

    async def hit(self, rule: str, client: str, *, must_work: bool) -> None:
        """Count one request of `client` for `rule`.

        Raises RateLimitedError if it is over the limit. If Redis does not answer in time:
        raises RateLimitUnavailableError if `must_work`, otherwise lets the request pass.
        """
        limit = self._limits[rule]
        try:
            # Awaited, so other requests go on while this one waits for Redis. And never
            # for long: a Redis that hangs must not hold every request for seconds.
            async with asyncio.timeout(self._timeout):
                count, left_ms = await self._count(
                    keys=[self._key(rule, client)], args=[limit.seconds * 1000]
                )
            count, left_ms = int(count), int(left_ms)
        except (RedisError, OSError, TimeoutError, TypeError, ValueError) as error:
            # Never the key or the client: only what went wrong.
            logger.warning(
                "rate_limit_unavailable", rule=rule, error=type(error).__name__, refused=must_work
            )
            if must_work:
                raise RateLimitUnavailableError from None
            return
        if count > limit.times:
            # Rounded up: after this many seconds, the window is certainly over.
            retry_after = max(1, math.ceil(left_ms / 1000))
            logger.info("rate_limited", rule=rule, retry_after=retry_after)
            raise RateLimitedError(retry_after)
