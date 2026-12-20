"""Tests for the nonce store. Redis is a fake here: the real script runs in
tests/integration/test_google_nonce.py."""

import asyncio
import hashlib

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.exceptions import AuthenticationError
from app.services.google_identity import GoogleUnavailableError
from app.services.google_nonce import GoogleNonceError, GoogleNonceStore
from tests.conftest import ReadLogs
from tests.google_fakes import FakeNonceRedis, nonce_store_with


@pytest.fixture
def redis() -> FakeNonceRedis:
    return FakeNonceRedis()


@pytest.fixture
def store(redis: FakeNonceRedis) -> GoogleNonceStore:
    return nonce_store_with(redis)


async def refused(store: GoogleNonceStore, nonce: str, secret: str) -> GoogleNonceError:
    with pytest.raises(GoogleNonceError) as error:
        await store.consume(nonce, secret)
    return error.value


async def test_each_login_gets_its_own_random_nonce_and_secret(store: GoogleNonceStore) -> None:
    issued = [await store.issue() for _ in range(50)]

    texts = [one.nonce for one in issued] + [one.secret for one in issued]
    assert len(set(texts)) == 100  # none is given out twice, and no nonce is its own secret
    assert {len(text) for text in texts} == {43}  # 32 random bytes each
    assert {one.expires_in for one in issued} == {600}


async def test_redis_holds_only_hashes_for_ten_minutes(
    store: GoogleNonceStore, redis: FakeNonceRedis
) -> None:
    issued = await store.issue()

    [(key, (value, end))] = redis.entries.items()
    assert key == "google-nonce:" + hashlib.sha256(f"nonce:{issued.nonce}".encode()).hexdigest()
    assert value == hashlib.sha256(f"secret:{issued.secret}".encode()).hexdigest()
    assert end == 600
    # Whoever can read Redis can use neither of them.
    assert issued.nonce not in key + value
    assert issued.secret not in key + value


async def test_nonce_works_once_with_its_secret(
    store: GoogleNonceStore, redis: FakeNonceRedis
) -> None:
    issued = await store.issue()

    await store.consume(issued.nonce, issued.secret)

    assert redis.entries == {}
    await refused(store, issued.nonce, issued.secret)  # the second time


async def test_wrong_secret_is_refused_and_does_not_use_the_nonce_up(
    store: GoogleNonceStore, redis: FakeNonceRedis
) -> None:
    """Otherwise anybody who sees a nonce could spoil the login of the real user."""
    issued = await store.issue()
    other = await store.issue()
    before = dict(redis.entries)

    for _ in range(20):
        await refused(store, issued.nonce, other.secret)  # the secret of another login
    await refused(store, issued.nonce, issued.nonce)  # the nonce as its own secret

    assert redis.entries == before
    await store.consume(issued.nonce, issued.secret)  # the real user is not locked out
    await store.consume(other.nonce, other.secret)


async def test_nonce_stops_working_after_ten_minutes(
    store: GoogleNonceStore, redis: FakeNonceRedis
) -> None:
    early, late = await store.issue(), await store.issue()

    redis.later(599)
    await store.consume(early.nonce, early.secret)
    redis.later(2)

    await refused(store, late.nonce, late.secret)


async def test_nonce_that_was_never_given_out_is_refused(store: GoogleNonceStore) -> None:
    issued = await store.issue()
    invented = "A" * 43

    await refused(store, invented, issued.secret)
    await store.consume(issued.nonce, issued.secret)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "short",
        "A" * 42,
        "A" * 44,
        "A" * 100_000,
        "A" * 42 + "!",
        "A" * 42 + "é",
        "A" * 42 + "\ud800",  # half a character: cannot be turned into bytes
        "A" * 42 + "\x00",
        " " * 43,
    ],
)
async def test_text_that_is_no_nonce_of_ours_never_reaches_redis(
    store: GoogleNonceStore, redis: FakeNonceRedis, text: str
) -> None:
    issued = await store.issue()
    calls = redis.calls

    await refused(store, text, issued.secret)
    await refused(store, issued.nonce, text)

    assert redis.calls == calls
    await store.consume(issued.nonce, issued.secret)  # and it has used nothing up


async def test_every_refusal_gives_the_same_answer(
    store: GoogleNonceStore, redis: FakeNonceRedis
) -> None:
    """Unknown, expired, used, wrong secret: the caller cannot tell them apart."""
    issued, used, old = await store.issue(), await store.issue(), await store.issue()
    await store.consume(used.nonce, used.secret)

    errors = [
        await refused(store, "A" * 43, issued.secret),
        await refused(store, issued.nonce, used.secret),
        await refused(store, used.nonce, used.secret),
        await refused(store, "nonsense", "nonsense"),
    ]
    redis.later(601)
    errors.append(await refused(store, old.nonce, old.secret))

    assert {(error.status_code, error.code, error.message) for error in errors} == {
        (401, "google_nonce_invalid", "This sign-in with Google has expired. Please try again.")
    }
    assert all(isinstance(error, AuthenticationError) for error in errors)


@pytest.mark.parametrize("hangs", [False, True])
async def test_without_redis_no_login_starts_and_none_finishes(
    redis: FakeNonceRedis, read_logs: ReadLogs, hangs: bool
) -> None:
    store = nonce_store_with(redis, timeout=0.05)
    issued = await store.issue()
    redis.hangs = hangs
    redis.problem = None if hangs else RedisConnectionError("Connection refused")

    with pytest.raises(GoogleUnavailableError) as no_start:
        await store.issue()
    with pytest.raises(GoogleUnavailableError) as no_finish:
        await store.consume(issued.nonce, issued.secret)

    for error in (no_start.value, no_finish.value):
        assert (error.status_code, error.code) == (503, "google_unavailable")
        assert error.__cause__ is None
    lines = [line for line in read_logs() if line["event"] == "google_nonce_unavailable"]
    assert [(line["step"], line["level"]) for line in lines] == [
        ("issue", "error"),
        ("consume", "error"),
    ]


@pytest.mark.parametrize("reply", [2, -2, "yes", b"x", [1], 1.5])
async def test_answer_of_redis_that_makes_no_sense_lets_nobody_in(
    store: GoogleNonceStore, redis: FakeNonceRedis, reply: object
) -> None:
    issued = await store.issue()
    redis.reply = reply

    with pytest.raises(GoogleUnavailableError):
        await store.consume(issued.nonce, issued.secret)


async def test_nonce_that_redis_did_not_save_is_not_given_out(
    store: GoogleNonceStore, redis: FakeNonceRedis
) -> None:
    redis.reply = False  # SET ... NX found an entry with that name

    with pytest.raises(GoogleUnavailableError):
        await store.issue()


async def test_request_that_is_given_up_is_not_turned_into_an_error_of_redis(
    redis: FakeNonceRedis,
) -> None:
    store = nonce_store_with(redis, timeout=5)
    redis.hangs = True
    waiting = asyncio.create_task(store.issue())
    await asyncio.sleep(0.02)

    waiting.cancel()

    with pytest.raises(asyncio.CancelledError):
        await waiting


async def test_logs_never_hold_a_nonce_or_a_secret(
    store: GoogleNonceStore, redis: FakeNonceRedis, read_logs: ReadLogs
) -> None:
    issued, other = await store.issue(), await store.issue()
    await refused(store, issued.nonce, other.secret)
    await store.consume(issued.nonce, issued.secret)
    await refused(store, issued.nonce, issued.secret)
    await refused(store, "nonsense-" + issued.nonce, issued.secret)
    redis.problem = RedisConnectionError(f"lost while sending {other.nonce}")
    with pytest.raises(GoogleUnavailableError):
        await store.consume(other.nonce, other.secret)

    lines = read_logs()

    assert [line["reason"] for line in lines if line["event"] == "google_nonce_refused"] == [
        "wrong_secret",
        "unknown_expired_or_used",
        "malformed",
    ]
    written = str(lines)
    for private in (issued.nonce, issued.secret, other.nonce, other.secret, *redis.entries):
        assert private not in written
