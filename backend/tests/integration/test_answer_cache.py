"""The answer cache with the real Redis and the real PostgreSQL. OpenAI is a fake.

Uses database 1 of the Docker Redis, and keys with a prefix of this test run only. The app
itself uses database 0.
"""

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
from decimal import Decimal
from uuid import UUID, uuid4

import httpx2
import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine

from app.api.dependencies import get_chat_service
from app.llm.base import LLMError
from app.llm.local_provider import LocalProvider
from app.llm.tracing import LLMTracer
from app.main import create_app
from app.models import Message, MessageRole, UsageLog
from app.repositories.usage import UsageRepository
from app.schemas.chat import AgentDone, ChatText
from app.services.agent.document_tools import SearchDocuments
from app.services.agent.service import AgentService
from app.services.agent.tools import Toolbox
from app.services.answer_cache import AnswerCache
from app.services.chat import ChatNotFoundError, ChatService
from app.services.cost_guard import CostGuard, DailyLimitError
from app.services.llm import LLMService
from app.services.retrieval import Passage
from tests.agent_fakes import FakeRetrieval as AgentSearch
from tests.agent_fakes import passage
from tests.conftest import ReadLogs
from tests.integration.conftest import REDIS_URL, Sessions
from tests.integration.test_chat import (
    LOCAL_MODEL,
    PASSAGES,
    REAL_COST,
    FakeRetrieval,
    Setup,
    ask,
    read_done,
)
from tests.integration.test_chat_agent import says, searches
from tests.integration.test_documents import login
from tests.llm_fakes import FakeOpenAI, StreamedAnswer

pytestmark = pytest.mark.integration

QUESTION = "How long do cats sleep?"
TTL = 3600


def cats() -> StreamedAnswer:
    return StreamedAnswer("Cats sleep", " 15 hours [1].")


class Documents(FakeRetrieval):
    """A search of which the test chooses the passages, the documents and the settings."""

    def __init__(self) -> None:
        super().__init__(PASSAGES)
        self.indexes: dict[UUID | None, list[UUID]] = {None: [uuid4(), uuid4()]}
        self.settings: dict[str, str | int] = {"embedding_model": "small", "top_k": 5}
        self.asked_for_indexes = 0
        self.during_search: list[UUID] | None = None
        self.after_search: list[UUID] | None = None
        self.searched: list[list[UUID] | None] = []  # the indexes that each search was given

    def describe(self) -> dict[str, str | int]:
        return dict(self.settings)

    async def ready_indexes(self, owner_id: UUID) -> list[UUID]:
        self.asked_for_indexes += 1
        return list(self.indexes.get(owner_id, self.indexes[None]))

    async def search(
        self, owner_id: UUID, question: str, *, indexes: Sequence[UUID] | None = None
    ) -> list[Passage]:
        self.searched.append(None if indexes is None else list(indexes))
        if self.during_search is not None:  # the documents change at this moment
            self.indexes[None] = self.during_search
        found = await super().search(owner_id, question)
        if self.after_search is not None:  # and change again before the answer is stored
            self.indexes[None] = self.after_search
        return found


class World(Setup):
    def __init__(self, sessions: Sessions, redis: Redis, prefix: str) -> None:
        super().__init__(sessions)
        self.documents = Documents()
        self.retrieval = self.documents
        self.redis = redis
        self.prefix = prefix
        self.cache = AnswerCache(redis, ttl_seconds=TTL, timeout=2, prefix=prefix)

    def chat(
        self,
        openai: FakeOpenAI,
        *,
        cache: AnswerCache | None = None,
        limit: Decimal = Decimal(1),
        llama: FakeOpenAI | None = None,
        model: str = "gpt-6-luna",
    ) -> ChatService:
        tracer = LLMTracer(None, capture_content=False)
        guard = CostGuard(self.sessions, limit)
        local = None
        if llama is not None:
            provider = LocalProvider(llama.client, LOCAL_MODEL, timeout=5, max_concurrent=1)
            local = LLMService(provider, tracer, guard)
        return ChatService(
            self.sessions,
            self.retrieval,
            LLMService(openai.provider(model), tracer, guard),  # type: ignore[arg-type]
            local,
            cache=cache or self.cache,
        )

    async def keys(self) -> list[str]:
        return [key.decode() async for key in self.redis.scan_iter(match=f"{self.prefix}:*")]


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(REDIS_URL.removesuffix("/0") + "/1")
    yield client
    await client.aclose()


@pytest.fixture
async def world(sessions: Sessions, redis: Redis) -> AsyncIterator[World]:
    """Its keys have a name that only this test uses. They are deleted afterwards."""
    world = World(sessions, redis, f"test-answer-{uuid4().hex}")
    yield world
    if keys := await world.keys():
        await redis.delete(*keys)


@pytest.fixture
async def user(world: World) -> UUID:
    return await world.add_user("a@example.com")


# --- A hit ---


async def test_same_question_again_gets_the_saved_answer_and_nobody_is_asked(
    world: World, user: UUID
) -> None:
    openai = FakeOpenAI(cats().response())
    chat = world.chat(openai)

    text, first = await ask(chat, user, QUESTION)
    again, second = await ask(chat, user, QUESTION)

    assert text == again == "Cats sleep 15 hours [1]."
    assert (first.cached, first.cost_usd, first.cost_is_estimate) == (False, REAL_COST, False)
    assert (second.cached, second.cost_usd, second.cost_is_estimate) == (True, Decimal(0), False)
    assert (second.refused, second.model, second.text_removed) == (False, "gpt-6-luna", False)
    assert second.sources == first.sources != []  # the citations are the same ones
    # Neither the search, which pays for an embedding, nor the model was used again.
    assert (world.documents.searches, len(openai.requests)) == (1, 1)


async def test_cached_answer_is_saved_as_a_new_message_with_a_usage_row_of_zero(
    world: World, user: UUID
) -> None:
    chat = world.chat(FakeOpenAI(cats().response()))

    _, first = await ask(chat, user, QUESTION)
    _, second = await ask(chat, user, QUESTION)

    # A new conversation with its own two messages: the history shows both questions.
    assert second.session_id != first.session_id
    assert second.message_id != first.message_id
    saved = await world.messages()
    assert [message.role for message in saved] == [MessageRole.USER, MessageRole.ASSISTANT] * 2
    assert saved[2].content == QUESTION
    assert (saved[3].id, saved[3].session_id) == (second.message_id, second.session_id)
    assert (saved[3].content, saved[3].sources) == (saved[1].content, saved[1].sources)
    assert (saved[3].model, saved[3].steps, saved[3].text_removed) == ("gpt-6-luna", None, False)
    usage = sorted(await world.usage(), key=lambda row: row.created_at)
    assert [(row.operation, row.provider) for row in usage] == [
        ("chat", "openai"),
        ("chat_cached", "cache"),
    ]
    hit = usage[1]
    assert (hit.cost_usd, hit.input_tokens, hit.output_tokens) == (Decimal(0), 0, 0)
    assert (hit.user_id, hit.model, hit.is_estimate) == (user, "gpt-6-luna", False)
    assert hit.request_id not in (None, usage[0].request_id)


async def test_redis_holds_one_pointer_for_one_hour_and_no_text(world: World, user: UUID) -> None:
    chat = world.chat(FakeOpenAI(cats().response()))

    _, first = await ask(chat, user, QUESTION)
    await ask(chat, user, QUESTION)

    [key] = await world.keys()  # the hit has not added a second one
    assert key.startswith(f"{world.prefix}:{user}:")
    value = (await world.redis.get(key)).decode()
    assert value == str(first.message_id)
    assert TTL - 10 < await world.redis.ttl(key) <= TTL  # and the hit has not renewed it
    for secret in ("cats", "Cats", "sleep", "hours"):
        assert secret not in key + value


async def test_cached_answer_goes_into_the_conversation_that_was_named(
    world: World, user: UUID
) -> None:
    chat = world.chat(FakeOpenAI(cats().response()))
    _, first = await ask(chat, user, QUESTION)

    _, second = await ask(chat, user, QUESTION, first.session_id)

    assert (second.cached, second.session_id) == (True, first.session_id)
    assert [message.session_id for message in await world.messages()] == [first.session_id] * 4


async def test_conversation_of_somebody_else_is_refused_before_the_cache_is_read(
    world: World, user: UUID
) -> None:
    stranger = await world.add_user("b@example.com")
    chat = world.chat(FakeOpenAI(cats().response()))
    _, first = await ask(chat, user, QUESTION)
    _, theirs = await ask(world.chat(FakeOpenAI(cats().response())), stranger, "Other?")

    with pytest.raises(ChatNotFoundError):
        await ask(chat, user, QUESTION, theirs.session_id)

    assert len(await world.messages()) == 4  # nothing was added to their conversation


async def test_spaces_and_line_breaks_do_not_matter_but_every_other_difference_does(
    world: World, user: UUID
) -> None:
    openai = FakeOpenAI(cats().response(), cats().response(), cats().response())
    chat = world.chat(openai)
    await ask(chat, user, QUESTION)

    _, spaced = await ask(chat, user, "  How long\n do   cats sleep? ")
    _, other_case = await ask(chat, user, QUESTION.lower())
    _, other_words = await ask(chat, user, "How long do dogs sleep?")

    assert [spaced.cached, other_case.cached, other_words.cached] == [True, False, False]
    assert len(openai.requests) == 3


async def test_answer_expires(world: World, user: UUID) -> None:
    openai = FakeOpenAI(cats().response(), cats().response())
    short = AnswerCache(world.redis, ttl_seconds=1, timeout=2, prefix=world.prefix)
    chat = world.chat(openai, cache=short)
    await ask(chat, user, QUESTION)
    [key] = await world.keys()
    assert 0 < await world.redis.pttl(key) <= 1000

    await world.redis.pexpire(key, 1)  # as if the hour was over
    await asyncio.sleep(0.05)
    _, later = await ask(chat, user, QUESTION)

    assert (later.cached, len(openai.requests)) == (False, 2)


# --- Each user alone ---


async def test_another_user_with_the_same_question_and_documents_gets_no_cached_answer(
    world: World, user: UUID
) -> None:
    stranger = await world.add_user("b@example.com")
    openai = FakeOpenAI(cats().response(), StreamedAnswer("Dogs [2].").response())
    chat = world.chat(openai)
    await ask(chat, user, QUESTION)

    text, theirs = await ask(chat, stranger, QUESTION)

    assert (text, theirs.cached) == ("Dogs [2].", False)
    assert len(openai.requests) == 2
    keys = await world.keys()
    assert len(keys) == 2
    assert sorted(key.split(":")[1] for key in keys) == sorted([str(user), str(stranger)])


async def test_pointer_to_the_answer_of_somebody_else_is_not_followed(
    world: World, user: UUID, read_logs: ReadLogs
) -> None:
    """Even if Redis is wrong, PostgreSQL gives an answer only to its owner."""
    stranger = await world.add_user("b@example.com")
    openai = FakeOpenAI(cats().response(), StreamedAnswer("Dogs [2].").response())
    chat = world.chat(openai)
    _, mine = await ask(chat, user, QUESTION)
    theirs = world.cache.key(
        stranger, QUESTION, indexes=world.documents.indexes[None], settings=chat_settings(world)
    )
    await world.redis.set(theirs, str(mine.message_id), ex=60)  # an attack, or a bug

    text, done = await ask(chat, stranger, QUESTION)

    assert (text, done.cached) == ("Dogs [2].", False)
    assert "answer_cache_entry_refused" in str(read_logs())


def chat_settings(world: World) -> dict[str, str | int]:
    """What ChatService adds to the settings of the search, for the default model."""
    return {
        **world.documents.describe(),
        "chat_model": "gpt-6-luna",
        "prompt": "answer@1",
        "max_passages_bytes": 40_000,
        "max_output_tokens": 1000,
    }


async def test_the_key_of_the_chat_is_the_one_that_this_test_file_expects(
    world: World, user: UUID
) -> None:
    """Guards chat_settings() above: if it is wrong, the test before it proves nothing."""
    await ask(world.chat(FakeOpenAI(cats().response())), user, QUESTION)

    expected = world.cache.key(
        user, QUESTION, indexes=world.documents.indexes[None], settings=chat_settings(world)
    )
    assert await world.keys() == [expected]


@pytest.mark.parametrize(
    "value",
    [
        str(uuid4()),  # an answer that does not exist
        "not an id",
        "",
    ],
)
async def test_strange_entry_is_a_miss(world: World, user: UUID, value: str) -> None:
    openai = FakeOpenAI(cats().response(), cats().response())
    chat = world.chat(openai)
    await ask(chat, user, QUESTION)
    [key] = await world.keys()
    await world.redis.set(key, value, ex=60)

    text, done = await ask(chat, user, QUESTION)

    assert (text, done.cached) == ("Cats sleep 15 hours [1].", False)
    assert len(openai.requests) == 2


# --- What changes the key ---


async def test_changed_documents_get_a_fresh_answer_and_the_old_state_keeps_its_own(
    world: World, user: UUID
) -> None:
    openai = FakeOpenAI(
        cats().response(),
        StreamedAnswer("Dogs [2].").response(),
        StreamedAnswer("Both [1] [2].").response(),
    )
    chat = world.chat(openai)
    before = world.documents.indexes[None]
    await ask(chat, user, QUESTION)

    world.documents.indexes[None] = [*before, uuid4()]  # a new document is ready
    text, fresh = await ask(chat, user, QUESTION)
    _, again = await ask(chat, user, QUESTION)
    assert (text, fresh.cached, again.cached) == ("Dogs [2].", False, True)

    world.documents.indexes[None] = [before[0], uuid4()]  # one was indexed again
    text, reindexed = await ask(chat, user, QUESTION)
    assert (text, reindexed.cached) == ("Both [1] [2].", False)

    world.documents.indexes[None] = [before[0]]  # one was removed, or has failed
    world.documents.passages = []  # so that a miss is seen without a fourth reply
    _, removed = await ask(chat, user, QUESTION)
    assert (removed.cached, removed.refused) == (False, True)

    world.documents.indexes[None] = list(reversed(before))  # the first state, in another order
    old_text, old = await ask(chat, user, QUESTION)
    assert (old_text, old.cached) == ("Cats sleep 15 hours [1].", True)
    assert len(openai.requests) == 3


async def test_document_that_changes_while_the_answer_is_written_is_not_cached(
    world: World, user: UUID, read_logs: ReadLogs
) -> None:
    openai = FakeOpenAI(cats().response(), StreamedAnswer("Dogs [2].").response())
    chat = world.chat(openai)
    before = world.documents.indexes[None]
    world.documents.during_search = [*before, uuid4()]

    _, first = await ask(chat, user, QUESTION)

    # The passages came from other documents than the key names. So nothing was stored:
    # neither for the old documents nor for the new ones.
    assert first.cached is False
    assert await world.keys() == []
    assert "documents_changed" in str(read_logs())
    world.documents.during_search = None
    text, second = await ask(chat, user, QUESTION)
    assert (text, second.cached) == ("Dogs [2].", False)  # the model was asked again


async def test_answer_is_made_from_exactly_the_documents_that_its_key_names(
    world: World, user: UUID
) -> None:
    """A document comes and goes while the answer is written. The key is the same before and
    after, so the answer is stored. That is right: the search never saw the other document."""
    openai = FakeOpenAI(cats().response())
    chat = world.chat(openai)
    before = list(world.documents.indexes[None])
    world.documents.during_search = [*before, uuid4()]
    world.documents.after_search = before

    await ask(chat, user, QUESTION)

    assert world.documents.searched == [before]  # not "whatever is ready now"
    [key] = await world.keys()
    assert key == world.cache.key(user, QUESTION, indexes=before, settings=chat_settings(world))
    world.documents.during_search = world.documents.after_search = None
    _, again = await ask(chat, user, QUESTION)
    assert again.cached is True


async def test_other_model_other_prompt_and_other_search_settings_change_the_key(
    world: World, user: UUID
) -> None:
    indexes = [uuid4()]
    settings: dict[str, str | int] = {"chat_model": "gpt-6-luna", "prompt": "answer@1", "top_k": 5}
    key = world.cache.key(user, QUESTION, indexes=indexes, settings=settings)

    others = [
        world.cache.key(uuid4(), QUESTION, indexes=indexes, settings=settings),
        world.cache.key(user, QUESTION + "?", indexes=indexes, settings=settings),
        world.cache.key(user, QUESTION, indexes=[uuid4()], settings=settings),
        world.cache.key(user, QUESTION, indexes=[*indexes, uuid4()], settings=settings),
        world.cache.key(user, QUESTION, indexes=[], settings=settings),
        *[
            world.cache.key(user, QUESTION, indexes=indexes, settings=settings | change)
            for change in (
                {"chat_model": "gpt-4o-mini"},
                {"prompt": "answer@2"},
                {"top_k": 6},
                {"embedding_model": "large"},
            )
        ],
    ]

    assert len({key, *others}) == len(others) + 1
    same = dict(reversed(settings.items()))  # the order of the settings does not matter
    assert world.cache.key(user, QUESTION, indexes=indexes, settings=same) == key
    # No part can run into the next one and make two different questions look equal.
    one = world.cache.key(user, 'a", "indexes": ["b', indexes=[], settings={})
    two = world.cache.key(user, "a", indexes=[], settings={})
    assert one != two


async def test_answer_of_another_chat_model_is_not_given_again(world: World, user: UUID) -> None:
    older = FakeOpenAI(cats().response())
    newer = FakeOpenAI(StreamedAnswer("Dogs [2].").response())
    await ask(world.chat(older, model="gpt-4o-mini"), user, QUESTION)

    text, done = await ask(world.chat(newer), user, QUESTION)  # the model was changed

    assert (text, done.cached, done.model) == ("Dogs [2].", False, "gpt-6-luna")


# --- What is never cached ---


@pytest.mark.parametrize(
    "first",
    [
        StreamedAnswer("NO_ANSWER"),  # a refusal
        StreamedAnswer("Everybody knows that."),  # no source: a refusal as well
        StreamedAnswer("Cats sleep [1]. ", "Dogs never sleep."),  # its end was removed
        StreamedAnswer("Cats sleep [1]. Dogs", finish_reason="length"),  # cut off by the model
        StreamedAnswer("Cats sleep [1].", finish_reason="content_filter"),
    ],
)
async def test_refusals_and_incomplete_answers_are_not_cached(
    world: World, user: UUID, first: StreamedAnswer
) -> None:
    openai = FakeOpenAI(first.response(), cats().response())
    chat = world.chat(openai)

    _, one = await ask(chat, user, QUESTION)
    assert await world.keys() == []
    text, two = await ask(chat, user, QUESTION)

    assert (one.cached, two.cached) == (False, False)
    assert text == "Cats sleep 15 hours [1]."  # the model was asked again
    assert len(openai.requests) == 2


async def test_failed_answer_is_not_cached(world: World, user: UUID) -> None:
    broken = StreamedAnswer("Cats sleep [1].", problem=httpx2.ReadError("lost"))
    openai = FakeOpenAI(broken.response(), cats().response())
    chat = world.chat(openai)

    with pytest.raises(LLMError):
        await ask(chat, user, QUESTION)
    assert await world.keys() == []
    _, done = await ask(chat, user, QUESTION)

    assert done.cached is False


async def test_without_ready_documents_nothing_is_cached(world: World, user: UUID) -> None:
    world.documents.indexes[None] = []
    world.documents.passages = []
    chat = world.chat(FakeOpenAI())

    _, one = await ask(chat, user, QUESTION)
    _, two = await ask(chat, user, QUESTION)

    assert (one.refused, two.refused, two.cached) == (True, True, False)
    assert await world.keys() == []


async def test_local_model_neither_fills_the_cache_nor_reads_it(world: World, user: UUID) -> None:
    openai = FakeOpenAI(cats().response())
    llama = FakeOpenAI(
        StreamedAnswer("Local [1].").response(), StreamedAnswer("Local [2].").response()
    )
    chat = world.chat(openai, llama=llama)

    _, local = await ask(chat, user, QUESTION, model="local")
    assert await world.keys() == []  # its answer was not stored
    _, default = await ask(chat, user, QUESTION)  # this one is
    text, local_again = await ask(chat, user, QUESTION, model="local")

    assert (local.cached, default.cached, local_again.cached) == (False, False, False)
    assert (text, local_again.model) == ("Local [2].", LOCAL_MODEL)  # not the answer of OpenAI
    assert (len(openai.requests), len(llama.requests)) == (1, 2)


async def test_agent_neither_reads_the_cache_nor_fills_it(world: World, user: UUID) -> None:
    openai = FakeOpenAI(
        cats().response(),
        searches(),
        says("The agent says 15 hours [1]."),
        searches(),
        says("The agent says it again [1]."),
    )
    llm = LLMService(
        openai.provider(),
        LLMTracer(None, capture_content=False),
        CostGuard(world.sessions, Decimal(1)),
    )
    tools = Toolbox([SearchDocuments(AgentSearch(passage("Cats sleep 15 hours.", page=4)))])
    agent = AgentService(world.sessions, llm, tools, max_cost=Decimal("0.01"))
    chat = ChatService(world.sessions, world.retrieval, llm, agent=agent, cache=world.cache)
    _, normal = await ask(chat, user, QUESTION)  # the normal chat fills the cache
    [key] = await world.keys()
    looked = world.documents.asked_for_indexes

    answers = []
    for _ in range(2):  # the same question, with the agent
        events = [event async for event in chat.answer_with_agent(user, QUESTION, None)]
        text, done = events[-2], events[-1]
        assert isinstance(text, ChatText) and isinstance(done, AgentDone)
        assert done.cost_usd is not None and done.cost_usd > 0
        answers.append(text.text)

    # It got neither the cached answer nor its own first one again.
    assert answers == ["The agent says 15 hours [1].", "The agent says it again [1]."]
    assert world.documents.asked_for_indexes == looked  # it did not even make a key
    assert await world.keys() == [key]
    assert (await world.redis.get(key)).decode() == str(normal.message_id)
    text_again, normal_again = await ask(chat, user, QUESTION)
    assert (text_again, normal_again.cached) == ("Cats sleep 15 hours [1].", True)
    assert len(openai.requests) == 5


# --- Problems ---


@pytest.fixture
async def silent_redis() -> AsyncIterator[Redis]:
    """A Redis that takes the connection and never answers."""

    async def hold(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await reader.read()
        finally:
            writer.close()

    server = await asyncio.start_server(hold, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = Redis.from_url(f"redis://127.0.0.1:{port}/0")
    yield client
    await client.aclose()
    server.close()


async def test_redis_that_is_down_means_that_the_model_answers_as_always(
    world: World, user: UUID, read_logs: ReadLogs
) -> None:
    down = Redis.from_url("redis://127.0.0.1:1/0")  # nothing listens there
    cache = AnswerCache(down, ttl_seconds=TTL, timeout=2, prefix=world.prefix)
    openai = FakeOpenAI(cats().response(), cats().response())
    chat = world.chat(openai, cache=cache)

    text, one = await ask(chat, user, QUESTION)
    _, two = await ask(chat, user, QUESTION)
    await down.aclose()

    assert text == "Cats sleep 15 hours [1]."
    assert (one.cached, two.cached) == (False, False)
    assert (one.cost_usd, two.cost_usd) == (REAL_COST, REAL_COST)  # both are paid and recorded
    assert len(openai.requests) == 2
    assert "answer_cache_unavailable" in str(read_logs())


async def test_redis_that_does_not_answer_costs_only_its_short_timeout(
    world: World, user: UUID, silent_redis: Redis
) -> None:
    cache = AnswerCache(silent_redis, ttl_seconds=TTL, timeout=0.2, prefix=world.prefix)
    chat = world.chat(FakeOpenAI(cats().response()), cache=cache)

    async with asyncio.timeout(5):  # two waits of 0.2 seconds: one to read, one to write
        text, done = await ask(chat, user, QUESTION)

    assert (text, done.cached) == ("Cats sleep 15 hours [1].", False)


async def test_broken_cache_does_not_switch_off_the_daily_limit(world: World, user: UUID) -> None:
    down = Redis.from_url("redis://127.0.0.1:1/0")
    cache = AnswerCache(down, ttl_seconds=TTL, timeout=2, prefix=world.prefix)
    openai = FakeOpenAI(cats().response())
    chat = world.chat(openai, cache=cache, limit=Decimal("0.0000001"))

    with pytest.raises(DailyLimitError):
        await ask(chat, user, QUESTION)
    await down.aclose()

    assert openai.requests == []
    assert await world.messages() == []


async def test_cached_answer_needs_no_budget_but_a_new_question_still_does(
    world: World, user: UUID
) -> None:
    await ask(world.chat(FakeOpenAI(cats().response())), user, QUESTION)
    openai = FakeOpenAI()
    poor = world.chat(openai, limit=Decimal("0.0000001"))  # the budget is used up

    _, again = await ask(poor, user, QUESTION)  # costs nothing, so nothing is refused
    with pytest.raises(DailyLimitError):
        await ask(poor, user, "And dogs?")

    assert (again.cached, again.cost_usd) == (True, Decimal(0))
    assert openai.requests == []


async def test_same_question_twice_at_the_same_moment_is_answered_twice(
    world: World, user: UUID
) -> None:
    openai = FakeOpenAI(cats().response(), cats().response())
    chat = world.chat(openai)

    (_, one), (_, two) = await asyncio.gather(ask(chat, user, QUESTION), ask(chat, user, QUESTION))
    _, three = await ask(chat, user, QUESTION)

    # Nobody waits for the other one. Both are real answers, and one of them is kept.
    assert (one.cached, two.cached, three.cached) == (False, False, True)
    [key] = await world.keys()
    assert (await world.redis.get(key)).decode() in (str(one.message_id), str(two.message_id))


# --- Through the API ---


async def test_done_event_says_that_the_answer_was_cached(
    world: World, engine: AsyncEngine
) -> None:
    openai = FakeOpenAI(cats().response())
    chat = world.chat(openai)
    api = create_app()
    api.state.engine, api.state.session_factory = engine, world.sessions
    api.dependency_overrides[get_chat_service] = lambda: chat
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        alice = await login(client, "alice@example.com")
        without_login = await client.post("/api/v1/chat", json={"question": QUESTION})
        first = await client.post("/api/v1/chat", json={"question": QUESTION}, headers=alice)
        second = await client.post("/api/v1/chat", json={"question": QUESTION}, headers=alice)
        history = await client.get(
            f"/api/v1/chat/sessions/{read_done(second)['session_id']}", headers=alice
        )

    assert without_login.status_code == 401  # the cache is behind the login
    assert read_done(first)["cached"] is False
    assert Decimal(str(read_done(first)["cost_usd"])) == REAL_COST
    assert read_done(second)["cached"] is True
    assert Decimal(str(read_done(second)["cost_usd"])) == 0  # zero, and not "unknown"
    assert read_done(second)["cost_is_estimate"] is False
    assert "Cats sleep 15 hours [1]." in second.text
    assert read_done(second)["sources"] == read_done(first)["sources"]
    question, answer = history.json()["messages"]
    assert (question["content"], answer["content"]) == (QUESTION, "Cats sleep 15 hours [1].")
    assert answer["sources"] == read_done(first)["sources"]
    assert len(openai.requests) == 1


# --- Problems that are not Redis ---


class NoKeys(AnswerCache):
    """A cache with a bug: it cannot even say where an answer belongs."""

    def key(
        self,
        user_id: UUID,
        question: str,
        *,
        indexes: Sequence[UUID],
        settings: Mapping[str, str | int],
    ) -> str:
        raise RuntimeError("a bug")


async def test_cache_with_a_bug_is_skipped_and_the_model_answers(
    world: World, user: UUID, read_logs: ReadLogs
) -> None:
    openai = FakeOpenAI(cats().response(), cats().response())
    cache = NoKeys(world.redis, ttl_seconds=TTL, timeout=2, prefix=world.prefix)
    chat = world.chat(openai, cache=cache)

    text, one = await ask(chat, user, QUESTION)
    _, two = await ask(chat, user, QUESTION)

    assert text == "Cats sleep 15 hours [1]."
    assert (one.cached, two.cached) == (False, False)
    assert (one.cost_usd, two.cost_usd) == (REAL_COST, REAL_COST)
    assert len(openai.requests) == 2
    assert await world.keys() == []
    skipped = [line for line in read_logs() if line["event"] == "answer_cache_skipped"]
    assert [(line["step"], line["level"]) for line in skipped] == [("key", "error")] * 2


async def test_saved_answer_that_cannot_be_read_any_more_is_a_miss(
    world: World, user: UUID, read_logs: ReadLogs
) -> None:
    """For example an answer from before a change of how sources are saved."""
    openai = FakeOpenAI(cats().response(), cats().response())
    chat = world.chat(openai)
    _, first = await ask(chat, user, QUESTION)
    async with world.sessions() as session:
        await session.execute(
            update(Message)
            .where(Message.id == first.message_id)
            .values(sources=[{"number": "one"}])
        )
        await session.commit()

    text, second = await ask(chat, user, QUESTION)

    assert (text, second.cached, second.cost_usd) == ("Cats sleep 15 hours [1].", False, REAL_COST)
    assert len(openai.requests) == 2
    skipped = [line for line in read_logs() if line["event"] == "answer_cache_skipped"]
    assert [line["step"] for line in skipped] == ["read"]
    # The fresh answer has taken the place of the broken one. No third request is made:
    # the fake OpenAI has no third reply.
    _, third = await ask(chat, user, QUESTION)
    assert (third.cached, third.sources) == (True, second.sources)


async def test_cached_answer_is_given_even_if_its_usage_row_cannot_be_written(
    world: World, user: UUID, monkeypatch: pytest.MonkeyPatch, read_logs: ReadLogs
) -> None:
    chat = world.chat(FakeOpenAI(cats().response()))
    await ask(chat, user, QUESTION)
    real_add = UsageRepository.add

    async def add(self: UsageRepository, usage: UsageLog) -> None:
        if usage.provider == "cache":
            raise OSError("the database is busy")
        await real_add(self, usage)

    monkeypatch.setattr(UsageRepository, "add", add)

    text, second = await ask(chat, user, QUESTION)

    assert (text, second.cached, second.cost_usd) == ("Cats sleep 15 hours [1].", True, Decimal(0))
    assert len(await world.messages()) == 4  # the answer itself is saved
    assert [row.operation for row in await world.usage()] == ["chat"]  # only the row is missing
    assert "cache_hit_not_recorded" in str(read_logs())
