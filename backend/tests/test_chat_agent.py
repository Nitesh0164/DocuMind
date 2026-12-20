"""What the chat service checks before the agent may start. Nothing here needs a database."""

from collections.abc import AsyncGenerator
from contextlib import aclosing
from typing import cast
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.llm.local_provider import LocalProvider
from app.models import ContentType
from app.schemas.chat import ChatSource, ChatStep, ModelChoice, SummarySource, WebSource
from app.services.agent.run import Source
from app.services.agent.service import AgentAnswer, AgentService, AgentStep
from app.services.chat import (
    AgentModelError,
    AgentNotAvailableError,
    ChatService,
    WebSearchNotAvailableError,
    to_source,
    to_step,
)
from app.services.llm import LLMService
from tests.agent_fakes import USER_ID, FakeRetrieval
from tests.llm_fakes import FakeOpenAI
from tests.test_llm_service import NO_TRACING, FakeGuard


class FakeAgent:
    """Stands for AgentService. It only notes that it was started."""

    model = "gpt-6-luna"

    def __init__(self) -> None:
        self.runs: list[tuple[UUID, str, bool]] = []
        self.ends_without_answer = False  # a bug of the agent

    async def answer(
        self, user_id: UUID, question: str, *, web_search: bool, execution_id: str
    ) -> AsyncGenerator[AgentStep | AgentAnswer]:
        self.runs.append((user_id, question, web_search))
        if self.ends_without_answer:
            return
        raise RuntimeError("Started. These tests end before the database is needed.")
        yield  # makes this a generator


class World:
    def __init__(self, *, agent: bool = True, web: bool = False, local: bool = False) -> None:
        self.openai = FakeOpenAI()  # the paid model
        self.llama = FakeOpenAI()  # the local model
        self.agent = FakeAgent()
        self.retrieval = FakeRetrieval()
        guard = FakeGuard()
        local_llm = None
        if local:
            provider = LocalProvider(self.llama.client, "local-test", timeout=5, max_concurrent=1)
            local_llm = LLMService(provider, NO_TRACING, guard)
        self.service = ChatService(
            cast(async_sessionmaker[AsyncSession], None),
            self.retrieval,
            LLMService(self.openai.provider(), NO_TRACING, guard),
            local_llm,
            agent=cast(AgentService, self.agent) if agent else None,
            web_search=web,
        )

    async def ask(self, model: ModelChoice = "default", *, web: bool = False) -> None:
        events = self.service.answer_with_agent(USER_ID, "Why?", None, model, web_search=web)
        async with aclosing(events):
            await anext(events)

    def assert_nothing_was_asked(self) -> None:
        """Neither the agent nor any model, and no search: nothing answered in its place."""
        assert self.agent.runs == []
        assert self.openai.requests == []
        assert self.llama.requests == []
        assert self.retrieval.searches == []


async def test_agent_that_is_switched_off_is_refused_and_the_normal_chat_does_not_answer() -> None:
    world = World(agent=False)

    with pytest.raises(AgentNotAvailableError) as refused:
        await world.ask()

    assert (refused.value.status_code, refused.value.code) == (409, "agent_not_available")
    world.assert_nothing_was_asked()


@pytest.mark.parametrize("local_is_on", [True, False])
async def test_agent_with_the_local_model_is_refused_and_no_paid_model_answers_instead(
    local_is_on: bool,
) -> None:
    world = World(local=local_is_on)

    with pytest.raises(AgentModelError) as refused:
        await world.ask("local")

    # The same answer whether the local model exists or not: it tells nothing about it.
    assert (refused.value.status_code, refused.value.code) == (409, "agent_model_not_supported")
    world.assert_nothing_was_asked()


async def test_web_search_that_is_switched_off_is_refused_and_no_run_starts_without_it() -> None:
    world = World(web=False)

    with pytest.raises(WebSearchNotAvailableError) as refused:
        await world.ask(web=True)

    assert (refused.value.status_code, refused.value.code) == (409, "web_search_not_available")
    world.assert_nothing_was_asked()


@pytest.mark.parametrize(("asked", "allowed"), [(True, True), (False, False)])
async def test_agent_is_told_exactly_what_the_user_allowed(asked: bool, allowed: bool) -> None:
    world = World(web=True)

    with pytest.raises(RuntimeError, match="Started"):
        await world.ask(web=asked)

    # A server that can search the web does not make every question a web question.
    assert world.agent.runs == [(USER_ID, "Why?", allowed)]
    assert world.openai.requests == []


@pytest.mark.parametrize(
    ("agent", "web", "expected"),
    [
        (False, False, {"available": False, "web_search": False, "model": None}),
        (True, False, {"available": True, "web_search": False, "model": "gpt-6-luna"}),
        (True, True, {"available": True, "web_search": True, "model": "gpt-6-luna"}),
        # The web search is a tool of the agent. Without the agent there is none.
        (False, True, {"available": False, "web_search": False, "model": None}),
    ],
)
def test_service_says_what_a_question_may_ask_for(
    agent: bool, web: bool, expected: dict[str, object]
) -> None:
    assert World(agent=agent, web=web).service.agent_info().model_dump() == expected


def test_agent_and_web_search_are_off_unless_somebody_switches_them_on() -> None:
    service = ChatService(
        cast(async_sessionmaker[AsyncSession], None),
        FakeRetrieval(),
        LLMService(FakeOpenAI().provider(), NO_TRACING, FakeGuard()),
    )

    assert service.agent_info().model_dump() == {
        "available": False,
        "web_search": False,
        "model": None,
    }


# --- What is shown and saved of a run


def test_step_is_passed_on_as_it_is() -> None:
    step = AgentStep(2, "web_search", False, "The web search failed.", (3, 4))

    assert to_step(step) == ChatStep(
        number=2, tool="web_search", ok=False, note="The web search failed.", sources=[3, 4]
    )
    # Exactly these fields. There is none for arguments, results or thoughts.
    assert set(ChatStep.model_fields) == {"number", "tool", "ok", "note", "sources"}


def test_each_kind_of_source_keeps_what_it_needs() -> None:
    document_id, chunk_id = uuid4(), uuid4()
    passage = Source(
        1,
        "passage",
        document_id=document_id,
        chunk_id=chunk_id,
        filename="film.mp4",
        type=ContentType.VIDEO,
        start_seconds=3.0,
        end_seconds=9.5,
    )
    summary = Source(2, "summary", document_id=document_id, filename="a.pdf", type=ContentType.PDF)
    web = Source(3, "web", url="https://example.org/law", title="Law")

    assert to_source(passage) == ChatSource(
        number=1,
        document_id=document_id,
        chunk_id=chunk_id,
        filename="film.mp4",
        type=ContentType.VIDEO,
        page=None,
        start_seconds=3.0,
        end_seconds=9.5,
    )
    assert to_source(summary) == SummarySource(
        kind="summary", number=2, document_id=document_id, filename="a.pdf", type=ContentType.PDF
    )
    assert to_source(web) == WebSource(
        kind="web", number=3, url="https://example.org/law", title="Law"
    )
    assert [to_source(s).kind for s in (passage, summary, web)] == ["passage", "summary", "web"]


@pytest.mark.parametrize(
    "source",
    [
        Source(1, "web"),
        Source(1, "summary", filename="a.pdf", type=ContentType.PDF),
        Source(1, "passage", document_id=uuid4(), filename="a.pdf", type=ContentType.PDF),
    ],
)
def test_source_that_lacks_something_is_an_error_and_not_a_guess(source: Source) -> None:
    with pytest.raises(ValueError, match="has no"):
        to_source(source)


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "data:text/html,x", "//example.org", " https://example.org", ""]
)
def test_link_of_a_web_source_is_http_or_https_and_nothing_else(url: str) -> None:
    with pytest.raises(ValidationError):
        to_source(Source(1, "web", url=url, title="x"))


async def test_agent_that_ends_without_an_answer_is_an_error_and_not_an_empty_answer() -> None:
    """Nothing is saved then: the database of this test does not even exist."""
    world = World()
    world.agent.ends_without_answer = True

    with pytest.raises(RuntimeError, match="The agent ended without an answer"):
        await world.ask("default")

    assert len(world.agent.runs) == 1
