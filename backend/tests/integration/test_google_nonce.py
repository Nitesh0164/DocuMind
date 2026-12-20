"""The nonce store with the real Redis: here the Lua script itself runs, and Redis itself
lets the entries expire.

Uses database 1 of the Docker Redis, and keys with a prefix of this test run only. The app
uses database 0.
"""

import asyncio
import re
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from app.services.google_identity import GoogleUnavailableError
from app.services.google_nonce import GoogleNonceError, GoogleNonceStore, IssuedNonce
from tests.integration.conftest import REDIS_URL

pytestmark = pytest.mark.integration


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(REDIS_URL.removesuffix("/0") + "/1")
    yield client
    await client.aclose()


@pytest.fixture
async def prefix(redis: Redis) -> AsyncIterator[str]:
    """A name that only this test uses. Its keys are deleted afterwards."""
    prefix = f"test-nonce-{uuid4().hex}"
    yield prefix
    keys = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
    if keys:
        await redis.delete(*keys)


@pytest.fixture
def store(redis: Redis, prefix: str) -> GoogleNonceStore:
    return GoogleNonceStore(redis, ttl_seconds=600, timeout=2, prefix=prefix)


async def keys_of(redis: Redis, prefix: str) -> list[str]:
    return [key.decode() async for key in redis.scan_iter(match=f"{prefix}:*")]


async def works(store: GoogleNonceStore, issued: IssuedNonce, secret: str | None = None) -> bool:
    try:
        await store.consume(issued.nonce, issued.secret if secret is None else secret)
    except GoogleNonceError:
        return False
    return True


async def test_entry_holds_only_hashes_and_ends_after_ten_minutes(
    store: GoogleNonceStore, redis: Redis, prefix: str
) -> None:
    issued = await store.issue()

    [key] = await keys_of(redis, prefix)
    value = (await redis.get(key)).decode()
    assert re.fullmatch(rf"{prefix}:[0-9a-f]{{64}}", key)
    assert re.fullmatch(r"[0-9a-f]{64}", value)
    assert issued.nonce not in key + value
    assert issued.secret not in key + value
    # In milliseconds. Never -1, which would be an entry that stays for ever.
    assert 599_000 < await redis.pttl(key) <= 600_000


async def test_nonce_works_once_and_its_entry_is_gone(
    store: GoogleNonceStore, redis: Redis, prefix: str
) -> None:
    issued = await store.issue()

    assert await works(store, issued)

    assert await keys_of(redis, prefix) == []
    assert not await works(store, issued)


async def test_wrong_secret_changes_nothing_in_redis(
    store: GoogleNonceStore, redis: Redis, prefix: str
) -> None:
    issued, other = await store.issue(), await store.issue()
    keys = await keys_of(redis, prefix)
    before = {key: await redis.get(key) for key in keys}
    assert len(before) == 2

    results = await asyncio.gather(
        *(works(store, issued, other.secret) for _ in range(30)),
        *(works(store, issued, "A" * 43) for _ in range(30)),
    )

    assert not any(results)
    assert {key: await redis.get(key) for key in await keys_of(redis, prefix)} == before
    # The end of an entry was not moved either: a wrong secret cannot keep a nonce alive.
    for key in keys:
        assert 590_000 < await redis.pttl(key) <= 600_000
    assert await works(store, issued)  # the real user is not locked out
    assert await works(store, other)


async def test_of_many_copies_of_one_login_at_the_same_moment_exactly_one_passes(
    store: GoogleNonceStore, redis: Redis, prefix: str
) -> None:
    """With "read the entry, then delete it" as two commands, more than one would pass."""
    issued = await store.issue()

    results = await asyncio.gather(*(works(store, issued) for _ in range(50)))

    assert sum(results) == 1
    assert await keys_of(redis, prefix) == []


async def test_right_and_wrong_secrets_mixed_at_the_same_moment_let_one_pass(
    store: GoogleNonceStore,
) -> None:
    issued = await store.issue()
    secrets = [issued.secret, "B" * 43] * 25

    results = await asyncio.gather(*(works(store, issued, secret) for secret in secrets))

    assert sum(results) == 1
    assert results[1::2] == [False] * 25  # never one with the wrong secret


async def test_two_stores_share_the_entries_as_two_api_processes_would(
    store: GoogleNonceStore, redis: Redis, prefix: str
) -> None:
    second = GoogleNonceStore(redis, ttl_seconds=600, timeout=2, prefix=prefix)
    issued = await store.issue()  # the first process starts the login

    results = await asyncio.gather(*(works(one, issued) for one in (store, second) * 10))

    assert sum(results) == 1  # whichever process gets the token


async def test_redis_itself_deletes_a_nonce_that_is_too_old(redis: Redis, prefix: str) -> None:
    store = GoogleNonceStore(redis, ttl_seconds=1, timeout=2, prefix=prefix)
    old = await store.issue()
    assert len(await keys_of(redis, prefix)) == 1

    await asyncio.sleep(1.3)

    assert await keys_of(redis, prefix) == []
    assert not await works(store, old)
    fresh = await store.issue()  # a new start works
    assert await works(store, fresh)


async def test_logins_do_not_touch_each_other(store: GoogleNonceStore) -> None:
    many = await asyncio.gather(*(store.issue() for _ in range(20)))

    results = await asyncio.gather(*(works(store, issued) for issued in many))

    assert all(results)
    assert not any(await asyncio.gather(*(works(store, issued) for issued in many)))


async def test_redis_that_is_not_there_lets_nobody_in(prefix: str) -> None:
    nowhere = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.5)
    store = GoogleNonceStore(nowhere, ttl_seconds=600, timeout=1, prefix=prefix)
    try:
        with pytest.raises(GoogleUnavailableError):
            await store.issue()
        with pytest.raises(GoogleUnavailableError):
            await store.consume("A" * 43, "B" * 43)
    finally:
        await nowhere.aclose()
