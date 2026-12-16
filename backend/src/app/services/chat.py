"""Answers a question from the user's own documents, with citations.

1. Check that the conversation belongs to the user.
2. Find the best passages.
3. Ask the model, and let only cited text through.
4. Save the question and the answer together. If anything fails before, neither is saved.

No database connection is held while we wait for OpenAI or the user.
"""

import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from http import HTTPStatus
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.llm.base import ChatMessage
from app.llm.prompts import ANSWER, get_prompt
from app.models import ChatSession, Message, MessageRole
from app.repositories.chat import ChatRepository
from app.schemas.chat import ChatDone, ChatSource, ChatText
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


class ChatService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        retrieval: RetrievalService,
        llm: LLMService,
    ) -> None:
        self._session_factory = session_factory
        self._retrieval = retrieval
        self._llm = llm

    async def answer(
        self, user_id: UUID, question: str, session_id: UUID | None
    ) -> AsyncGenerator[ChatText | ChatDone]:
        """Yield pieces of the answer, then ChatDone. Use it with aclosing().

        Problems that are known before the first text are raised before the first event.
        """
        if session_id is not None:
            async with self._session_factory() as session:
                if not await ChatRepository(session).exists(user_id, session_id):
                    raise ChatNotFoundError

        passages = limit_size(await self._retrieval.search(user_id, question))
        citations = CitationFilter(len(passages))
        pieces: list[str] = []
        if passages:
            stream = self._llm.stream(
                build_messages(question, passages),
                operation=OPERATION,
                user_id=user_id,
                prompt=get_prompt(ANSWER),
            )
            async with aclosing(stream):
                async for piece in stream:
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
                page=passages[number - 1].page,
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
                model=self._llm.model if passages else None,
            ),
            sources,
        )
        logger.info("question_answered", refused=refused, sources=len(sources))
        if refused:
            yield ChatText(text=REFUSAL)
        yield done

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
            session_id=chat.id, message_id=answer.id, refused=not sources, sources=sources
        )
