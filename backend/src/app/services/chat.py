"""Answers a question from the user's own documents, with citations.

1. Check that the conversation belongs to the user.
2. Find the best passages.
3. Ask the model, and let only cited text through.
4. Save the question and the answer together. If anything fails before, neither is saved.
5. Read what all of this cost.

No database connection is held while we wait for OpenAI or the user.
"""

import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import bound_contextvars

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.llm.base import ChatMessage
from app.llm.prompts import ANSWER, get_prompt
from app.models import ChatSession, Message, MessageRole, UserRole
from app.repositories.chat import ChatRepository
from app.repositories.usage import UsageRepository
from app.schemas.chat import ChatDone, ChatModel, ChatSource, ChatText, ModelChoice
from app.services.citations import CitationFilter
from app.services.llm import LLMService
from app.services.retrieval import Passage, RetrievalService

logger = get_logger(__name__)

OPERATION = "chat"  # the name in cost reports
REFUSAL = "I could not find the answer in your documents."
TITLE_LENGTH = 200
# Passages are normally far below this. It keeps strange texts from using up the budget.
MAX_PASSAGES_BYTES = 40_000


class ChatNotFoundError(AppError):
    """Also for a conversation of somebody else, so that nobody learns that it exists."""

    status_code = HTTPStatus.NOT_FOUND
    code = "chat_not_found"

    def __init__(self) -> None:
        super().__init__("Conversation not found")


class ModelNotAvailableError(AppError):
    """The chosen model is switched off. We never answer with another model instead."""

    status_code = HTTPStatus.CONFLICT
    code = "model_not_available"

    def __init__(self) -> None:
        super().__init__("This model is not available. Choose another one.")


def build_messages(question: str, passages: Sequence[Passage]) -> list[ChatMessage]:
    """Rules and documents go into separate messages.

    JSON puts quotes around each text and escapes those inside it. So a passage cannot
    pretend to be the question, another passage or a new message.
    """
    content = {
        "passages": [
            {"number": number, "text": passage.text}
            for number, passage in enumerate(passages, start=1)
        ],
        "question": question,
    }
    return [
        ChatMessage("system", get_prompt(ANSWER).render()),
        ChatMessage("user", json.dumps(content, ensure_ascii=False)),
    ]


def limit_size(passages: Sequence[Passage]) -> list[Passage]:
    """Keep the best passages that fit."""
    kept: list[Passage] = []
    size = 0
    for passage in passages:
        size += len(json.dumps(passage.text, ensure_ascii=False).encode())
        if size > MAX_PASSAGES_BYTES:
            logger.warning("passages_left_out", number=len(passages) - len(kept))
            break
        kept.append(passage)
    return kept


async def mark_costs(stream: AsyncGenerator[str], execution_id: str) -> AsyncGenerator[str]:
    """Pass the stream on, and let the cost guard see `execution_id` while it works.

    A generator shares its context variables with its caller. So the ID is set only while we
    wait for the next piece, and never while the caller has control. Otherwise two answers
    that are read in turns would see each other's ID.
    """
    try:
        while True:
            with bound_contextvars(execution_id=execution_id):
                try:
                    piece = await anext(stream)
                except StopAsyncIteration:
                    return
            yield piece
    finally:
        with bound_contextvars(execution_id=execution_id):
            await stream.aclose()


class ChatService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        retrieval: RetrievalService,
        llm: LLMService,
        local: LLMService | None = None,
        *,
        local_is_experimental: bool = False,
    ) -> None:
        self._session_factory = session_factory
        self._retrieval = retrieval
        self._llm = llm  # the default
        self._local = local  # None if the local model is switched off
        # True: the local model has not passed the quality gate, so only admins may use it.
        self._local_is_experimental = local_is_experimental

    def _local_for(self, role: UserRole | None) -> LLMService | None:
        """The local model, if a user with this role may use it.

        Decided here and not in the browser: a hidden button stops nobody.
        """
        if self._local_is_experimental and role is not UserRole.ADMIN:
            return None
        return self._local

    def models(self, role: UserRole | None = None) -> list[ChatModel]:
        """What a user with this role can choose, the default first."""
        models = [ChatModel(id="default", name=self._llm.model, local=False)]
        if (local := self._local_for(role)) is not None:
            models.append(
                ChatModel(
                    id="local",
                    name=local.model,
                    local=True,
                    experimental=self._local_is_experimental,
                )
            )
        return models

    def _choose(self, model: ModelChoice, role: UserRole | None) -> LLMService:
        """Exactly the model that was asked for, or an error. Never another one.

        The error is the same for "switched off" and "not for you", so nobody learns from it
        that an experiment is running.
        """
        if model == "default":
            return self._llm
        if (local := self._local_for(role)) is None:
            raise ModelNotAvailableError
        return local

    async def answer(
        self,
        user_id: UUID,
        question: str,
        session_id: UUID | None,
        model: ModelChoice = "default",
        role: UserRole | None = None,
    ) -> AsyncGenerator[ChatText | ChatDone]:
        """Yield pieces of the answer, then ChatDone. Use it with aclosing().

        Problems that are known before the first text are raised before the first event.
        `role` is the role of the user. Without it, an experimental model is refused.
        """
        # First: a search that nobody can answer would cost money.
        llm = self._choose(model, role)
        if session_id is not None:
            async with self._session_factory() as session:
                if not await ChatRepository(session).exists(user_id, session_id):
                    raise ChatNotFoundError

        # Marks the usage rows of this answer. Never from the client, so it is unique.
        execution_id = uuid4().hex
        with bound_contextvars(execution_id=execution_id):
            passages = limit_size(await self._retrieval.search(user_id, question))
        citations = CitationFilter(len(passages))
        pieces: list[str] = []
        if passages:
            stream = llm.stream(
                build_messages(question, passages),
                operation=OPERATION,
                user_id=user_id,
                prompt=get_prompt(ANSWER),
            )
            async with aclosing(mark_costs(stream, execution_id)) as marked:
                async for piece in marked:
                    if text := citations.feed(piece):
                        pieces.append(text)
                        yield ChatText(text=text)
            if text := citations.finish():
                pieces.append(text)
                yield ChatText(text=text)

        refused = not citations.cited
        sources = [
            ChatSource(
                number=number,
                document_id=passages[number - 1].document_id,
                chunk_id=passages[number - 1].chunk_id,
                filename=passages[number - 1].filename,
                type=passages[number - 1].type,
                page=passages[number - 1].page,
                start_seconds=passages[number - 1].start_seconds,
                end_seconds=passages[number - 1].end_seconds,
            )
            for number in sorted(citations.cited)
        ]
        done = await self._save(
            user_id,
            session_id,
            question,
            Message(
                role=MessageRole.ASSISTANT,
                content=REFUSAL if refused else "".join(pieces).strip(),
                sources=[source.model_dump(mode="json") for source in sources],
                model=llm.model if passages else None,
            ),
            sources,
        )
        # After saving: the user has paid for the answer, so nothing may stop it now.
        cost, is_estimate = await self._read_cost(user_id, execution_id)
        done = done.model_copy(update={"cost_usd": cost, "cost_is_estimate": is_estimate})
        logger.info(
            "question_answered",
            refused=refused,
            sources=len(sources),
            model=done.model,
            execution_id=execution_id,
            cost_usd=None if cost is None else f"{cost:f}",
        )
        if refused:
            yield ChatText(text=REFUSAL)
        yield done

    async def _read_cost(self, user_id: UUID, execution_id: str) -> tuple[Decimal | None, bool]:
        """Never raises. An answer without its cost is better than no answer."""
        try:
            async with self._session_factory() as session:
                return await UsageRepository(session).cost_of_execution(user_id, execution_id)
        except Exception:
            logger.exception("cost_not_read", execution_id=execution_id)
            return None, False

    async def _save(
        self,
        user_id: UUID,
        session_id: UUID | None,
        question: str,
        answer: Message,
        sources: list[ChatSource],
    ) -> ChatDone:
        async with self._session_factory() as session:
            repository = ChatRepository(session)
            if session_id is None:
                title = " ".join(question.split())[:TITLE_LENGTH]
                chat = ChatSession(user_id=user_id, title=title)
                await repository.add(chat)
            elif (existing := await repository.lock(user_id, session_id)) is not None:
                chat = existing
            else:
                raise ChatNotFoundError
            asked = Message(session_id=chat.id, role=MessageRole.USER, content=question)
            answer.session_id = chat.id
            await repository.add_messages(chat, asked, answer)
            await session.commit()
        return ChatDone(
            session_id=chat.id,
            message_id=answer.id,
            refused=not sources,
            sources=sources,
            model=answer.model,
        )
