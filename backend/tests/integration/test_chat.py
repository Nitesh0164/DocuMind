"""Answering questions with the real PostgreSQL. OpenAI is a fake.

Most tests also replace the search, to choose the passages themselves.
"""

import asyncio
from contextlib import aclosing
from decimal import Decimal
from uuid import UUID, uuid4

import httpx2
import pytest
from sqlalchemy import func, select

from app.llm.base import LLMUnavailableError
from app.llm.tracing import LLMTracer
from app.models import ChatSession, Message, MessageRole, UsageLog, User, UserRole
from app.schemas.chat import ChatDone, ChatText
from app.services.chat import REFUSAL, ChatNotFoundError, ChatService
from app.services.cost_guard import CostGuard, DailyLimitError
from app.services.llm import LLMService
from app.services.retrieval import Passage, RetrievalService
from tests.integration.conftest import Sessions
from tests.llm_fakes import FakeOpenAI, StreamedAnswer

pytestmark = pytest.mark.integration

PASSAGES = [
    Passage(uuid4(), uuid4(), "cats.pdf", 4, "Cats sleep 15 hours."),
    Passage(uuid4(), uuid4(), "dogs.pdf", 7, "Dogs need walks."),
]
REAL_COST = Decimal("0.00017")  # of the fake answer, see test_llm_service.py


class FakeRetrieval(RetrievalService):
    def __init__(self, passages: list[Passage]) -> None:
        self.passages = passages
        self.searches = 0

    async def search(self, owner_id: UUID, question: str) -> list[Passage]:
        self.searches += 1
        return self.passages


class Setup:
    def __init__(self, sessions: Sessions) -> None:
        self.sessions = sessions
        self.retrieval = FakeRetrieval(PASSAGES)

    def service(self, openai: FakeOpenAI, limit: Decimal = Decimal(1)) -> ChatService:
        llm = LLMService(
            openai.provider(),
            LLMTracer(None, capture_content=False),
            CostGuard(self.sessions, limit),
        )
        return ChatService(self.sessions, self.retrieval, llm)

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
    service: ChatService, user: UUID, question: str = "Why?", session_id: UUID | None = None
) -> tuple[str, ChatDone]:
    text = ""
    done = None
    async with aclosing(service.answer(user, question, session_id)) as events:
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


async def test_without_passages_the_model_is_not_asked(setup: Setup, user: UUID) -> None:
    setup.retrieval.passages = []
    openai = FakeOpenAI()

    text, done = await ask(setup.service(openai), user)

    assert (text, done.refused) == (REFUSAL, True)
    assert openai.requests == []
    assert (await setup.messages())[1].model is None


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
    await asyncio.wait(others, return_when=asyncio.FIRST_EXCEPTION)
    await asyncio.sleep(0.3)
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
