"""Answering questions with the real PostgreSQL. OpenAI is a fake.

Most tests also replace the search, to choose the passages themselves.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from decimal import Decimal
from uuid import UUID, uuid4

import httpx2
import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine
from structlog.contextvars import bound_contextvars, get_contextvars

from app.api.dependencies import get_chat_service
from app.llm.base import LLMUnavailableError
from app.llm.local_provider import LocalProvider
from app.llm.tracing import LLMTracer
from app.main import create_app
from app.models import ChatSession, Message, MessageRole, UsageLog, User, UserRole
from app.repositories.usage import UsageRepository
from app.schemas.chat import ChatDone, ChatModel, ChatText, ModelChoice
from app.services.chat import (
    REFUSAL,
    ChatNotFoundError,
    ChatService,
    ModelNotAvailableError,
    mark_costs,
)
from app.services.cost_guard import CostGuard, DailyLimitError
from app.services.llm import LLMService
from app.services.retrieval import Passage, RetrievalService
from tests.conftest import ReadLogs
from tests.integration.conftest import Sessions
from tests.integration.test_documents import login
from tests.llm_fakes import FakeOpenAI, StreamedAnswer, error

pytestmark = pytest.mark.integration

PASSAGES = [
    Passage(uuid4(), uuid4(), "cats.pdf", 4, "Cats sleep 15 hours."),
    Passage(uuid4(), uuid4(), "dogs.pdf", 7, "Dogs need walks."),
]
REAL_COST = Decimal("0.00017")  # of the fake answer, see test_llm_service.py
LOCAL_MODEL = "documind-test"


class FakeRetrieval(RetrievalService):
    def __init__(self, passages: list[Passage]) -> None:
        self.passages = passages
        self.searches = 0

    async def search(
        self, owner_id: UUID, question: str, *, indexes: Sequence[UUID] | None = None
    ) -> list[Passage]:
        self.searches += 1
        return self.passages


class Setup:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.retrieval = FakeRetrieval(PASSAGES)

    def service(
        self,
        openai: FakeOpenAI,
        limit: Decimal = Decimal(1),
        llama: FakeOpenAI | None = None,
        *,
        experimental: bool = False,
    ) -> ChatService:
        """`llama` is the fake llama-server. Without it, the local model is switched off.

        `experimental`: as with LOCAL_MODEL_EXPERIMENTAL, so only admins may use it.
        """
        tracer = LLMTracer(None, capture_content=False)
        guard = CostGuard(self.sessions, limit)
        local = None
        if llama is not None:
            provider = LocalProvider(llama.client, LOCAL_MODEL, timeout=5, max_concurrent=1)
            local = LLMService(provider, tracer, guard)
        return ChatService(
            self.sessions,
            self.retrieval,
            LLMService(openai.provider(), tracer, guard),
            local,
            local_is_experimental=experimental,
        )

    async def add_user(self, email: str) -> UUID:
        async with self.sessions() as session:
            user = User(email=email, password_hash="x", role=UserRole.USER)  # noqa: S106
            session.add(user)
            await session.commit()
        return user.id

    async def messages(self) -> list[Message]:
        async with self.sessions() as session:
            return list(await session.scalars(select(Message).order_by(Message.sequence)))

    async def chats(self) -> list[ChatSession]:
        async with self.sessions() as session:
            return list(await session.scalars(select(ChatSession)))

    async def usage(self) -> list[UsageLog]:
        async with self.sessions() as session:
            return list(await session.scalars(select(UsageLog)))


@pytest.fixture
def setup(sessions: Sessions) -> Setup:
    return Setup(sessions)


@pytest.fixture
async def user(setup: Setup) -> UUID:
    return await setup.add_user("a@example.com")


async def ask(
    service: ChatService,
    user: UUID,
    question: str = "Why?",
    session_id: UUID | None = None,
    model: ModelChoice = "default",
    role: UserRole | None = None,
) -> tuple[str, ChatDone]:
    text = ""
    done = None
    async with aclosing(service.answer(user, question, session_id, model, role)) as events:
        async for event in events:
            match event:
                case ChatText():
                    assert done is None
                    text += event.text
                case ChatDone():
                    done = event
    assert done is not None
    return text, done


async def test_new_conversation_then_a_second_question(setup: Setup, user: UUID) -> None:
    openai = FakeOpenAI(
        StreamedAnswer("Cats sleep", " [1].").response(),
        StreamedAnswer("Dogs walk [2]. Cats sleep [1].").response(),
    )
    service = setup.service(openai)

    text, done = await ask(service, user, "How  long\ndo cats sleep?")

    assert (text, done.refused) == ("Cats sleep [1].", False)
    [source] = done.sources
    assert (source.number, source.filename, source.page) == (1, "cats.pdf", 4)
    assert (source.chunk_id, source.document_id) == (
        PASSAGES[0].chunk_id,
        PASSAGES[0].document_id,
    )
    [chat] = await setup.chats()
    assert (chat.id, chat.user_id, chat.title) == (
        done.session_id,
        user,
        "How long do cats sleep?",
    )

    _, second = await ask(service, user, "And dogs?", done.session_id)

    assert second.session_id == done.session_id
    assert [source.number for source in second.sources] == [1, 2]
    [later] = await setup.chats()
    assert later.updated_at > chat.updated_at
    saved = await setup.messages()
    assert [(m.role, m.content) for m in saved] == [
        (MessageRole.USER, "How  long\ndo cats sleep?"),
        (MessageRole.ASSISTANT, "Cats sleep [1]."),
        (MessageRole.USER, "And dogs?"),
        (MessageRole.ASSISTANT, "Dogs walk [2]. Cats sleep [1]."),
    ]
    assert saved[1].id == done.message_id
    assert saved[1].sources == [source.model_dump(mode="json")]
    assert [m.model for m in saved[:2]] == [None, "gpt-6-luna"]
    # Each question stands alone: the first one is not sent again.
    assert "How  long" not in str(openai.requests[1])


async def test_local_model_answers_for_free_and_openai_is_not_asked(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI()  # any request to it would fail the test
    llama = FakeOpenAI(StreamedAnswer("Cats sleep", " [1].").response())
    service = setup.service(openai, llama=llama)

    text, done = await ask(service, user, model="local")

    assert (text, done.refused, done.model) == ("Cats sleep [1].", False, LOCAL_MODEL)
    assert [source.filename for source in done.sources] == ["cats.pdf"]
    assert openai.requests == []
    assert len(llama.requests) == 1
    [usage] = await setup.usage()
    assert (usage.provider, usage.model, usage.operation) == ("local", LOCAL_MODEL, "chat")
    assert (usage.cost_usd, usage.is_estimate, usage.user_id) == (Decimal(0), False, user)
    assert (usage.input_tokens, usage.output_tokens) == (2000, 100)  # counted, although free
    assert (done.cost_usd, done.cost_is_estimate) == (Decimal(0), False)
    assert [m.model for m in await setup.messages()] == [None, LOCAL_MODEL]


async def test_local_model_must_cite_like_every_other_model(setup: Setup, user: UUID) -> None:
    llama = FakeOpenAI(StreamedAnswer("Cats sleep a lot. Invented [7].").response())

    text, done = await ask(setup.service(FakeOpenAI(), llama=llama), user, model="local")

    assert (text, done.refused, done.sources) == (REFUSAL, True, [])
    assert [m.content for m in await setup.messages()] == ["Why?", REFUSAL]


async def test_local_model_that_is_switched_off_is_refused_before_anything_is_done(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(StreamedAnswer("Cats [1].").response())
    service = setup.service(openai)

    with pytest.raises(ModelNotAvailableError):
        await ask(service, user, model="local")

    assert service.models() == [ChatModel(id="default", name="gpt-6-luna", local=False)]
    assert openai.requests == []  # and never answered by OpenAI instead
    assert setup.retrieval.searches == 0  # the search costs money
    assert await setup.messages() == []
    assert await setup.usage() == []


@pytest.mark.parametrize("role", [UserRole.USER, None])
async def test_experimental_local_model_is_refused_to_everybody_but_admins(
    setup: Setup, user: UUID, role: UserRole | None
) -> None:
    openai = FakeOpenAI(StreamedAnswer("Cats [1].").response())
    llama = FakeOpenAI(StreamedAnswer("Cats [1].").response())
    service = setup.service(openai, llama=llama, experimental=True)

    with pytest.raises(ModelNotAvailableError):
        await ask(service, user, model="local", role=role)

    assert service.models(role) == [ChatModel(id="default", name="gpt-6-luna", local=False)]
    assert (llama.requests, openai.requests) == ([], [])  # and never OpenAI instead
    assert setup.retrieval.searches == 0
    assert await setup.messages() == []

    _, done = await ask(service, user, role=role)  # the default works as always

    assert done.model == "gpt-6-luna"
    assert llama.requests == []


async def test_experimental_local_model_answers_an_admin_who_chooses_it(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(StreamedAnswer("Cats [1].").response())
    llama = FakeOpenAI(StreamedAnswer("Cats sleep [1].").response())
    service = setup.service(openai, llama=llama, experimental=True)

    assert service.models(UserRole.ADMIN) == [
        ChatModel(id="default", name="gpt-6-luna", local=False),
        ChatModel(id="local", name=LOCAL_MODEL, local=True, experimental=True),
    ]

    _, default = await ask(service, user, role=UserRole.ADMIN)

    assert default.model == "gpt-6-luna"  # an admin who chooses nothing gets OpenAI too
    assert llama.requests == []

    text, done = await ask(service, user, model="local", role=UserRole.ADMIN)

    assert (text, done.model) == ("Cats sleep [1].", LOCAL_MODEL)
    assert len(openai.requests) == 1  # only the first question


async def test_local_model_that_fails_is_an_error_and_openai_does_not_step_in(
    setup: Setup, user: UUID
) -> None:
    openai = FakeOpenAI(StreamedAnswer("Cats [1].").response())
    llama = FakeOpenAI(error(503))
    service = setup.service(openai, llama=llama)

    with pytest.raises(LLMUnavailableError):
        await ask(service, user, model="local")

    assert service.models() == [
        ChatModel(id="default", name="gpt-6-luna", local=False),
        ChatModel(id="local", name=LOCAL_MODEL, local=True),
    ]
    assert openai.requests == []
    assert len(llama.requests) == 1  # asked once, not again
    assert await setup.messages() == []
    [usage] = await setup.usage()
    assert (usage.provider, usage.cost_usd) == ("local", Decimal(0))


async def test_conversation_of_somebody_else_is_hidden_from_the_local_model_too(
    setup: Setup, user: UUID
) -> None:
    llama = FakeOpenAI(StreamedAnswer("Cats [1].").response())
    service = setup.service(FakeOpenAI(), llama=llama)
    _, done = await ask(service, user, model="local")
    stranger = await setup.add_user("b@example.com")

    with pytest.raises(ChatNotFoundError):
        await ask(service, stranger, session_id=done.session_id, model="local")

    assert len(llama.requests) == 1


async def test_conversation_of_somebody_else(setup: Setup, user: UUID) -> None:
    openai = FakeOpenAI(StreamedAnswer("Cats [1].").response())
    service = setup.service(openai)
    _, done = await ask(service, user)
    stranger = await setup.add_user("b@example.com")

    for asking, session_id in [(stranger, done.session_id), (user, uuid4())]:
        with pytest.raises(ChatNotFoundError):
            await ask(service, asking, session_id=session_id)

    assert setup.retrieval.searches == 1  # refused before anything is paid
    assert len(await setup.messages()) == 2


@pytest.mark.parametrize("written", ["NO_ANSWER", "Cats are great.", "Invented [7]."])
async def test_refusal_is_saved_and_nothing_else_is_shown(
    setup: Setup, user: UUID, written: str
) -> None:
    text, done = await ask(setup.service(FakeOpenAI(StreamedAnswer(written).response())), user)

    assert (text, done.refused, done.sources) == (REFUSAL, True, [])
    assert [m.content for m in await setup.messages()] == ["Why?", REFUSAL]
    [usage] = await setup.usage()
    assert (usage.operation, usage.cost_usd, usage.is_estimate) == ("chat", REAL_COST, False)
    assert (done.cost_usd, done.cost_is_estimate) == (REAL_COST, False)  # a refusal costs, too


async def test_without_passages_the_model_is_not_asked(setup: Setup, user: UUID) -> None:
    setup.retrieval.passages = []
    openai = FakeOpenAI()

    text, done = await ask(setup.service(openai), user)

    assert (text, done.refused) == (REFUSAL, True)
    assert openai.requests == []
    assert (await setup.messages())[1].model is None
    assert (done.cost_usd, done.cost_is_estimate) == (Decimal(0), False)


async def test_broken_answer_is_not_saved_but_charged(setup: Setup, user: UUID) -> None:
    broken = StreamedAnswer("Cats [1]. ", "More", problem=httpx2.ReadError("lost"))
    shown = []

    with pytest.raises(LLMUnavailableError):
        async with aclosing(
            setup.service(FakeOpenAI(broken.response())).answer(user, "Why?", None)
        ) as events:
            async for event in events:
                shown.append(event)

    assert shown == [ChatText(text="Cats [1]")]
    assert await setup.chats() == []
    [usage] = await setup.usage()
    assert usage.is_estimate
    assert usage.cost_usd > REAL_COST


async def test_cancelled_answer_is_not_saved_but_charged(setup: Setup, user: UUID) -> None:
    streamed = StreamedAnswer("Cats [1]. ", "More", pause_after=1)
    task = asyncio.create_task(ask(setup.service(FakeOpenAI(streamed.response())), user))
    await streamed.paused.wait()
    [reserved] = await setup.usage()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert streamed.closed
    assert await setup.chats() == []
    [usage] = await setup.usage()
    assert usage.is_estimate
    assert usage.cost_usd == reserved.cost_usd / 3  # one attempt was made, not three


async def test_questions_at_the_same_moment_share_one_budget(setup: Setup, user: UUID) -> None:
    openai = FakeOpenAI(*[StreamedAnswer("Cats [1].").response() for _ in range(6)])
    await ask(setup.service(openai), await setup.add_user("b@example.com"))
    openai.may_answer.clear()
    first = asyncio.create_task(ask(setup.service(openai), user))
    for _ in range(2):  # the other user's request and this one
        await openai.arrived.acquire()
    async with setup.sessions() as session:
        reserved = await session.scalar(
            select(func.sum(UsageLog.cost_usd)).where(UsageLog.user_id == user)
        )
    assert reserved is not None
    limited = setup.service(openai, limit=reserved * Decimal("2.5"))

    others = [asyncio.create_task(ask(limited, user)) for _ in range(4)]
    # OpenAI does not answer yet, so each question either waits there or was refused. Both
    # count as arrived. A question that asks after the answers could really fit into the budget.
    for other in others:
        other.add_done_callback(lambda _: openai.arrived.release())
    for _ in others:
        await openai.arrived.acquire()
    assert len(openai.requests) == 3
    assert sum(other.done() for other in others) == 3
    openai.may_answer.set()
    results = await asyncio.gather(first, *others, return_exceptions=True)

    assert sum(isinstance(result, DailyLimitError) for result in results) == 3
    assert len(openai.requests) == 3  # one of the other user, two of this one
    assert len(await setup.messages()) == 6


async def test_two_questions_in_one_conversation_stay_in_pairs(setup: Setup, user: UUID) -> None:
    openai = FakeOpenAI(*[StreamedAnswer("Cats [1].").response() for _ in range(5)])
    service = setup.service(openai)
    _, done = await ask(service, user)

    await asyncio.gather(*[ask(service, user, f"Q{n}", done.session_id) for n in range(4)])

    roles = [message.role for message in await setup.messages()]
    assert roles == [MessageRole.USER, MessageRole.ASSISTANT] * 5


# --- What an answer cost ---


@pytest.mark.parametrize(
    "replies",
    [
        [StreamedAnswer("Cats [1].", usage=False).response()],
        [httpx2.ReadError("lost"), StreamedAnswer("Cats [1].").response()],
    ],
    ids=["usage missing", "second attempt"],
)
async def test_uncertain_cost_is_an_estimate(
    setup: Setup, user: UUID, replies: list[httpx2.Response | Exception]
) -> None:
    _, done = await ask(setup.service(FakeOpenAI(*replies)), user)

    [usage] = await setup.usage()
    assert (done.cost_usd, done.cost_is_estimate) == (usage.cost_usd, True)
    assert usage.cost_usd > REAL_COST


async def test_answer_arrives_even_if_its_cost_cannot_be_read(
    setup: Setup, user: UUID, monkeypatch: pytest.MonkeyPatch, read_logs: ReadLogs
) -> None:
    async def fail(*_: object) -> None:
        raise RuntimeError("no database")

    monkeypatch.setattr(UsageRepository, "cost_of_execution", fail)

    text, done = await ask(setup.service(FakeOpenAI(StreamedAnswer("Cats [1].").response())), user)

    assert text == "Cats [1]."
    assert (done.cost_usd, done.cost_is_estimate) == (None, False)
    assert len(await setup.messages()) == 2
    assert "cost_not_read" in [line["event"] for line in read_logs()]


async def test_usage_row_and_log_lines_have_the_same_execution_id(
    setup: Setup, user: UUID, read_logs: ReadLogs
) -> None:
    service = setup.service(FakeOpenAI(StreamedAnswer("Cats [1].").response()))

    with bound_contextvars(request_id="from-the-client"):
        await ask(service, user)
        assert get_contextvars() == {"request_id": "from-the-client"}  # nothing is left behind

    [usage] = await setup.usage()
    assert usage.request_id is not None
    assert len(usage.request_id) == 32
    lines = {line["event"]: line for line in read_logs()}
    for event in ("llm_stream_finished", "question_answered"):
        assert lines[event]["execution_id"] == usage.request_id
        assert lines[event]["request_id"] == "from-the-client"


async def test_answers_read_in_turns_by_one_task_keep_their_ids() -> None:
    """Here both share their context variables, which normal requests never do."""

    async def show_id() -> AsyncGenerator[str]:
        for _ in range(3):
            yield get_contextvars()["execution_id"]

    first, second = mark_costs(show_id(), "first"), mark_costs(show_id(), "second")

    seen = [(await anext(first), await anext(second)) for _ in range(3)]

    assert seen == [("first", "second")] * 3
    assert "execution_id" not in get_contextvars()


def read_done(response: Response) -> dict[str, object]:
    last = response.text.strip().split("\n\n")[-1]
    name, data = last.split("\n")
    assert name == "event: done"
    done: dict[str, object] = json.loads(data.removeprefix("data: "))
    return done


async def test_equal_request_ids_at_the_same_moment_never_mix_costs(
    setup: Setup, engine: AsyncEngine
) -> None:
    """Two questions of one user and one of another, all with the request ID of the client."""
    openai = FakeOpenAI(
        StreamedAnswer("Cats [1].").response(),
        StreamedAnswer("Cats [1].", usage=False).response(),  # costs more, and is an estimate
        StreamedAnswer("Cats [1].").response(),
    )
    openai.may_answer.clear()
    api = create_app()
    api.state.engine, api.state.session_factory = engine, setup.sessions
    api.dependency_overrides[get_chat_service] = lambda: setup.service(openai)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        alice = await login(client, "alice@example.com")
        bob = await login(client, "bob@example.com")
        questions = [
            asyncio.create_task(
                client.post(
                    "/api/v1/chat",
                    json={"question": "Why?"},
                    headers={**user, "X-Request-ID": "the-same"},
                )
            )
            for user in (alice, alice, bob)
        ]
        for _ in questions:  # all of them have reserved their cost and wait for OpenAI
            await openai.arrived.acquire()
        openai.may_answer.set()
        responses = await asyncio.gather(*questions)

    assert {response.headers["x-request-id"] for response in responses} == {"the-same"}
    rows = await setup.usage()
    assert len({row.request_id for row in rows}) == 3
    recorded = sorted((f"{row.cost_usd:f}", row.is_estimate) for row in rows)
    shown = sorted(
        (done["cost_usd"], done["cost_is_estimate"]) for done in map(read_done, responses)
    )
    assert shown == recorded
    assert [estimate for _, estimate in shown].count(True) == 1


async def test_answer_that_lost_its_end_says_so_and_stays_cut(setup: Setup, user: UUID) -> None:
    openai = FakeOpenAI(
        StreamedAnswer("Cats sleep [1]. ", "Dogs never sleep.").response(),
        StreamedAnswer("Cats sleep [1].").response(),
        StreamedAnswer("Everybody knows that.").response(),
    )
    service = setup.service(openai)

    cut_text, cut = await ask(service, user)
    whole_text, whole = await ask(service, user)
    _, refused = await ask(service, user)

    # The sentence without a source is still not shown and not saved. Only the flag is new.
    assert (cut_text, cut.text_removed, cut.refused) == ("Cats sleep [1]", True, False)
    assert (whole_text, whole.text_removed) == ("Cats sleep [1].", False)
    assert (refused.refused, refused.text_removed) == (True, False)
    saved = await setup.messages()
    assert [(m.role, m.text_removed) for m in saved] == [
        (MessageRole.USER, False),
        (MessageRole.ASSISTANT, True),
        (MessageRole.USER, False),
        (MessageRole.ASSISTANT, False),
        (MessageRole.USER, False),
        (MessageRole.ASSISTANT, False),
    ]
    assert "Dogs" not in saved[1].content


class VanishingChat(FakeRetrieval):
    """While the search runs, the chat is deleted, as another request of the user could do."""

    def __init__(self, sessions: Sessions) -> None:
        super().__init__(PASSAGES)
        self._sessions = sessions
        self.chat_id: UUID | None = None

    async def search(
        self, owner_id: UUID, question: str, *, indexes: Sequence[UUID] | None = None
    ) -> list[Passage]:
        found = await super().search(owner_id, question)
        if self.chat_id is not None:
            async with self._sessions() as session:
                await session.execute(delete(ChatSession).where(ChatSession.id == self.chat_id))
                await session.commit()
        return found


async def test_chat_that_disappears_while_its_answer_is_written_gets_no_orphan_messages(
    setup: Setup, user: UUID
) -> None:
    """The chat is checked before the model is paid, and again, locked, when the answer is
    saved. Only the second check can see this."""
    setup.retrieval = VanishingChat(setup.sessions)
    openai = FakeOpenAI(
        StreamedAnswer("Cats [1].").response(), StreamedAnswer("Cats [1].").response()
    )
    service = setup.service(openai)
    _, done = await ask(service, user)
    setup.retrieval.chat_id = done.session_id

    with pytest.raises(ChatNotFoundError):
        await ask(service, user, session_id=done.session_id)

    assert await setup.chats() == []  # and no new chat was made in its place
    assert await setup.messages() == []
    # The second answer was written and paid. Its cost is recorded, although it has no home.
    assert len(openai.requests) == 2
    assert [row.operation for row in await setup.usage()] == ["chat", "chat"]
    assert all(not row.is_estimate for row in await setup.usage())
