"""Tests for the answer cache without Redis: its keys, and what it does if Redis fails.

The real Redis is used in integration/test_answer_cache.py.
"""

import asyncio
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError

from app.services.answer_cache import CACHE_VERSION, AnswerCache, normalize
from tests.conftest import ReadLogs

USER = UUID("11111111-1111-4111-8111-111111111111")
QUESTION = "What do cats eat? PRIVATE-QUESTION"
INDEXES = [uuid4(), uuid4()]
SETTINGS: dict[str, str | int] = {"chat_model": "gpt-6-luna", "prompt": "answer@1", "top_k": 5}
ANSWER_ID = uuid4()


class FakeRedis:
    """As much of Redis as the cache uses. `problem` is raised, `slow` never answers."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}
        self.lifetimes: dict[str, int] = {}
        self.problem: Exception | None = None
        self.slow = False
        self.calls = 0

    async def _work(self) -> None:
        self.calls += 1
        if self.slow:
            await asyncio.Event().wait()
        if self.problem is not None:
            raise self.problem

    async def get(self, key: str) -> Any:  # noqa: ANN401
        await self._work()
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int) -> None:
        await self._work()
        self.values[key] = value.encode()  # Redis gives bytes back
        self.lifetimes[key] = ex


@pytest.fixture
def redis() -> FakeRedis:
    return FakeRedis()


def cache_on(redis: FakeRedis, *, timeout: float = 1, prefix: str = "answer") -> AnswerCache:
    return AnswerCache(cast(Redis, redis), ttl_seconds=3600, timeout=timeout, prefix=prefix)


def key(cache: AnswerCache, **changes: Any) -> str:  # noqa: ANN401
    parts: dict[str, Any] = {
        "user_id": USER,
        "question": QUESTION,
        "indexes": INDEXES,
        "settings": SETTINGS,
    } | changes
    return cache.key(
        parts["user_id"], parts["question"], indexes=parts["indexes"], settings=parts["settings"]
    )


# --- The key ---


def test_spaces_and_line_breaks_do_not_make_another_question() -> None:
    assert normalize("  What do\n\tcats   eat? ") == "What do cats eat?"
    assert normalize("") == normalize(" \n ") == ""


def test_same_question_about_the_same_documents_has_the_same_key(redis: FakeRedis) -> None:
    cache = cache_on(redis)

    assert key(cache) == key(cache)
    spaced = "  " + QUESTION.replace(" ", "\n \t") + "  "
    assert key(cache) == key(cache, question=spaced)
    # The order in which the documents or the settings are named means nothing.
    assert key(cache) == key(cache, indexes=list(reversed(INDEXES)))
    assert key(cache) == key(cache, settings=dict(reversed(list(SETTINGS.items()))))
    assert redis.calls == 0  # a key needs no Redis


@pytest.mark.parametrize(
    "changes",
    [
        {"user_id": uuid4()},
        {"question": QUESTION.lower()},  # only spaces are ignored, nothing else
        {"question": QUESTION + "?"},
        {"indexes": INDEXES[:1]},  # a document was removed
        {"indexes": [*INDEXES, uuid4()]},  # a document was added
        {"indexes": [INDEXES[0], uuid4()]},  # a document was indexed again
        {"indexes": []},
        {"settings": SETTINGS | {"chat_model": "gpt-4o-mini"}},
        {"settings": SETTINGS | {"prompt": "answer@2"}},
        {"settings": SETTINGS | {"top_k": 6}},
        {"settings": SETTINGS | {"top_k": "5"}},  # a text is not a number
        {"settings": SETTINGS | {"new": 1}},
    ],
)
def test_every_change_of_what_an_answer_depends_on_changes_the_key(
    redis: FakeRedis, changes: dict[str, Any]
) -> None:
    cache = cache_on(redis)

    assert key(cache, **changes) != key(cache)


def test_parts_of_a_key_cannot_run_into_each_other(redis: FakeRedis) -> None:
    """A question that looks like the next part of the key is still only a question."""
    cache = cache_on(redis)
    one, other = uuid4(), uuid4()

    plain = cache.key(USER, "a", indexes=[one, other], settings={})
    tricky = cache.key(USER, f'a", "indexes": ["{one}", "{other}"]', indexes=[], settings={})

    assert plain != tricky


def test_key_names_the_user_but_never_the_question(redis: FakeRedis) -> None:
    found = key(cache_on(redis, prefix="test"))

    prefix, user, digest = found.split(":")
    assert (prefix, user) == ("test", str(USER))
    assert len(digest) == 64  # SHA-256
    assert int(digest, 16) >= 0
    for word in QUESTION.split():
        assert word.lower() not in found.lower()


def test_version_in_the_code_is_part_of_the_key(
    redis: FakeRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = cache_on(redis)
    before = key(cache)

    monkeypatch.setattr("app.services.answer_cache.CACHE_VERSION", CACHE_VERSION + 1)

    assert key(cache) != before  # so a change of the code can end all old answers


# --- Reading and writing ---


async def test_saved_answer_is_found_again_and_lives_for_the_time_to_live(
    redis: FakeRedis,
) -> None:
    cache = cache_on(redis)
    place = key(cache)

    assert await cache.get(place) is None
    await cache.put(place, ANSWER_ID)

    assert await cache.get(place) == ANSWER_ID
    assert redis.lifetimes == {place: 3600}
    assert await cache.get(key(cache, user_id=uuid4())) is None  # nobody else finds it


async def test_value_is_read_as_bytes_and_as_text(redis: FakeRedis) -> None:
    """The client of the app answers with bytes. One with decode_responses answers with text."""
    cache = cache_on(redis)
    redis.values = {"bytes": str(ANSWER_ID).encode(), "text": str(ANSWER_ID)}

    assert await cache.get("bytes") == ANSWER_ID
    assert await cache.get("text") == ANSWER_ID


@pytest.mark.parametrize("value", [b"", b"not-an-id", b"123", "PRIVATE-VALUE", b"\xff\xfe"])
async def test_strange_value_is_a_miss_and_not_an_error(
    redis: FakeRedis, read_logs: ReadLogs, value: bytes | str
) -> None:
    cache = cache_on(redis)
    redis.values["place"] = value

    assert await cache.get("place") is None

    (line,) = read_logs()
    assert (line["event"], line["step"]) == ("answer_cache_unavailable", "get")
    assert "PRIVATE" not in str(line)  # the log says that it failed, and not what was there


@pytest.mark.parametrize(
    "problem",
    [
        RedisConnectionError("refused PRIVATE-ADDRESS"),
        ResponseError("READONLY You can't write against a read only replica."),
        ConnectionResetError("reset"),
        TimeoutError("too slow"),
    ],
)
async def test_broken_redis_is_a_miss_and_never_breaks_the_answer(
    redis: FakeRedis, read_logs: ReadLogs, problem: Exception
) -> None:
    cache = cache_on(redis)
    redis.problem = problem

    assert await cache.get("place") is None
    await cache.put("place", ANSWER_ID)  # does not raise

    lines = read_logs()
    assert [(line["event"], line["level"], line["step"]) for line in lines] == [
        ("answer_cache_unavailable", "warning", "get"),
        ("answer_cache_unavailable", "warning", "put"),
    ]
    assert {line["error_type"] for line in lines} == {type(problem).__name__}
    assert "PRIVATE" not in str(lines)
    assert redis.values == {}


async def test_redis_that_does_not_answer_is_given_up_after_the_timeout(
    redis: FakeRedis, read_logs: ReadLogs
) -> None:
    cache = cache_on(redis, timeout=0.01)
    redis.slow = True

    async with asyncio.timeout(1):  # far less than "forever"
        assert await cache.get("place") is None
        await cache.put("place", ANSWER_ID)

    assert [line["error_type"] for line in read_logs()] == ["TimeoutError", "TimeoutError"]
    assert redis.calls == 2  # each was tried once, and not again


async def test_cancelling_the_request_is_not_swallowed(redis: FakeRedis) -> None:
    """A user who leaves cancels the task. The cache must not turn that into a miss."""
    cache = cache_on(redis, timeout=5)
    redis.slow = True

    task = asyncio.create_task(cache.get("place"))
    await asyncio.sleep(0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
