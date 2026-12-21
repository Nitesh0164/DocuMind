"""Answers a question from the user's own documents, with citations.

1. Check that the conversation belongs to the user.
2. Find the best passages.
3. Ask the model, and let only cited text through.
4. Save the question and the answer together. If anything fails before, neither is saved.
5. Read what all of this cost.

No database connection is held while we wait for OpenAI or the user.

Before step 2, the answer cache is asked: has this user asked the same question about the
same documents within the last hour? Then steps 2 and 3 are skipped, and the saved answer
is given again. Only the default model's answers are cached: see _cache_slot().

If the user asks for the agent, steps 2 and 3 are done by AgentService instead: see
answer_with_agent(). Everything else is the same, and answer() does not know the agent.
"""

import json
import time
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import bound_contextvars

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.llm.base import DEFAULT_MAX_OUTPUT_TOKENS, ChatMessage
from app.llm.prompts import ANSWER, get_prompt
from app.models import ChatSession, Message, MessageRole, UsageLog, UserRole
from app.models.usage import CACHE_HIT_OPERATION, CACHE_PROVIDER
from app.repositories.chat import ChatRepository
from app.repositories.usage import UsageRepository
from app.schemas.chat import (
    AgentDone,
    AnySource,
    ChatAgentResponse,
    ChatDone,
    ChatModel,
    ChatSource,
    ChatStep,
    ChatText,
    ModelChoice,
    SummarySource,
    WebSource,
)
from app.services.agent.run import Source
from app.services.agent.service import AgentAnswer, AgentService, AgentStep
from app.services.answer_cache import AnswerCache
from app.services.citations import CitationFilter
from app.services.llm import LLMService, StreamOutcome, milliseconds_since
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


class AgentNotAvailableError(AppError):
    """The agent is switched off. We never answer without it instead: the user asked for it."""

    status_code = HTTPStatus.CONFLICT
    code = "agent_not_available"

    def __init__(self) -> None:
        super().__init__("The agent is not available. Ask without it.")


class AgentModelError(AppError):
    """The agent was asked for together with another model than the default.

    The local model cannot use tools. We do not quietly ask the default model instead: that
    one costs money, and the user has chosen a model that does not.
    """

    status_code = HTTPStatus.CONFLICT
    code = "agent_model_not_supported"

    def __init__(self) -> None:
        super().__init__(
            "The agent works with the default model only. Choose it, or ask without the agent."
        )


class WebSearchNotAvailableError(AppError):
    """Web search is switched off. We never run the agent without it instead."""

    status_code = HTTPStatus.CONFLICT
    code = "web_search_not_available"

    def __init__(self) -> None:
        super().__init__("Web search is not available. Ask without it.")


@dataclass(frozen=True)
class CacheSlot:
    """Where an answer belongs in the cache, and the documents that its key names."""

    key: str
    indexes: list[UUID]  # the valid index of each ready document, when the key was made


@dataclass(frozen=True)
class CachedAnswer:
    """A saved answer of the same user that fits the question."""

    content: str
    sources: list[ChatSource]
    model: str


def to_step(step: AgentStep) -> ChatStep:
    """What the user is shown of a step. Its note was written by our code: see ToolOutcome."""
    return ChatStep(
        number=step.number,
        tool=step.tool,
        ok=step.ok,
        note=step.note,
        sources=list(step.sources),
    )


def to_source(source: Source) -> AnySource:
    """Raises ValueError if a source lacks what its kind needs. Then nothing is saved."""
    if source.kind == "web":
        if source.url is None:
            raise ValueError("A web source has no address")
        return WebSource(
            kind="web", number=source.number, url=source.url, title=source.title or source.url
        )
    if source.document_id is None or source.filename is None or source.type is None:
        raise ValueError("A source has no document")
    if source.kind == "summary":
        return SummarySource(
            kind="summary",
            number=source.number,
            document_id=source.document_id,
            filename=source.filename,
            type=source.type,
        )
    if source.chunk_id is None:
        raise ValueError("A passage has no ID")
    return ChatSource(
        number=source.number,
        document_id=source.document_id,
        chunk_id=source.chunk_id,
        filename=source.filename,
        type=source.type,
        page=source.page,
        start_seconds=source.start_seconds,
        end_seconds=source.end_seconds,
    )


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
        agent: AgentService | None = None,
        web_search: bool = False,
        cache: AnswerCache | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._cache = cache  # None if ANSWER_CACHE_ENABLED is off
        self._retrieval = retrieval
        self._llm = llm  # the default
        self._local = local  # None if the local model is switched off
        # True: the local model has not passed the quality gate, so only admins may use it.
        self._local_is_experimental = local_is_experimental
        self._agent = agent  # None if AGENT_ENABLED is off
        # True if the agent has the web search tool. The user must still allow each use.
        self._web_search = web_search and agent is not None

    def agent_info(self) -> ChatAgentResponse:
        """What a question may ask for. The browser shows its switches from this."""
        return ChatAgentResponse(
            available=self._agent is not None,
            web_search=self._web_search,
            model=None if self._agent is None else self._agent.model,
        )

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
        *,
        visitor_id: UUID | None = None,
    ) -> AsyncGenerator[ChatText | ChatDone]:
        """Yield pieces of the answer, then ChatDone. Use it with aclosing().

        Problems that are known before the first text are raised before the first event.
        `role` is the role of the user. Without it, an experimental model is refused.
        `visitor_id` is the login of a demo account: the conversation belongs to it.
        """
        # First: a search that nobody can answer would cost money.
        llm = self._choose(model, role)
        if session_id is not None:
            async with self._session_factory() as session:
                if not await ChatRepository(session).exists(
                    user_id, session_id, visitor_id=visitor_id
                ):
                    raise ChatNotFoundError

        # Marks the usage rows of this answer. Never from the client, so it is unique.
        execution_id = uuid4().hex
        started_at = time.perf_counter()
        slot = await self._cache_slot(user_id, question, llm)
        cache_key = None if slot is None else slot.key
        if cache_key is not None:
            cached = await self._find_cached(user_id, cache_key, llm)
            if cached is not None:
                # No search and no model: neither an embedding nor an answer is paid for.
                # Saved before the text is sent, so the user never sees an unsaved answer.
                done = await self._answer_again(
                    user_id,
                    session_id,
                    question,
                    cached,
                    execution_id,
                    started_at,
                    visitor_id=visitor_id,
                )
                yield ChatText(text=cached.content)
                yield done
                return

        with bound_contextvars(execution_id=execution_id):
            if slot is None:
                found = await self._retrieval.search(user_id, question)
            else:
                # Exactly the documents that the key names, and not what is ready a moment
                # later. So an answer can never be stored under the name of other documents.
                found = await self._retrieval.search(user_id, question, indexes=slot.indexes)
            passages = limit_size(found)
        citations = CitationFilter(len(passages))
        pieces: list[str] = []
        outcome = StreamOutcome()
        if passages:
            stream = llm.stream(
                build_messages(question, passages),
                operation=OPERATION,
                user_id=user_id,
                prompt=get_prompt(ANSWER),
                outcome=outcome,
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
                text_removed=citations.dropped,
            ),
            sources,
            visitor_id=visitor_id,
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
        # Only a whole answer with sources is worth giving again. Never a refusal, never an
        # answer that the model did not finish, and never one that lost text at its end.
        if cache_key is not None and not refused and outcome.is_complete and not citations.dropped:
            await self._remember(user_id, question, llm, cache_key, done.message_id)
        if refused:
            yield ChatText(text=REFUSAL)
        yield done

    async def _cache_slot(self, user_id: UUID, question: str, llm: LLMService) -> CacheSlot | None:
        """The place of this question in the answer cache, or None if it must not be used.

        Only the default model is cached. The local model costs nothing, and its answers
        are an experiment that must be seen fresh. The agent never comes here: it has its
        own method, and its answers depend on tools and on the web.
        Never raises: the cache may save work, but it may not break an answer.
        """
        if self._cache is None or llm is not self._llm:
            return None
        try:
            indexes = await self._retrieval.ready_indexes(user_id)
            if not indexes:
                return None  # nothing to search: the answer will be a refusal
            settings: dict[str, str | int] = {
                **self._retrieval.describe(),
                "chat_model": llm.model,
                "prompt": get_prompt(ANSWER).label,
                "max_passages_bytes": MAX_PASSAGES_BYTES,
                "max_output_tokens": DEFAULT_MAX_OUTPUT_TOKENS,
            }
            key = self._cache.key(user_id, question, indexes=indexes, settings=settings)
            return CacheSlot(key, indexes)
        except Exception:
            logger.exception("answer_cache_skipped", step="key")
            return None

    async def _find_cached(self, user_id: UUID, key: str, llm: LLMService) -> CachedAnswer | None:
        """The saved answer that the cache points to, if it may be given again. Never raises.

        Redis only names an answer. PostgreSQL decides: the answer must be in a conversation
        of this user, and it must be a whole answer with sources of this model.
        """
        if self._cache is None:
            return None
        try:
            message_id = await self._cache.get(key)
            if message_id is None:
                return None
            async with self._session_factory() as session:
                saved = await ChatRepository(session).get_answer(user_id, message_id)
            if (
                saved is None
                or saved.model != llm.model
                or saved.steps is not None  # written by the agent
                or saved.text_removed
                or not saved.sources
            ):
                logger.warning("answer_cache_entry_refused", found=saved is not None)
                return None
            sources = [ChatSource.model_validate(source) for source in saved.sources]
            return CachedAnswer(content=saved.content, sources=sources, model=llm.model)
        except Exception:
            logger.exception("answer_cache_skipped", step="read")
            return None

    async def _answer_again(
        self,
        user_id: UUID,
        session_id: UUID | None,
        question: str,
        cached: CachedAnswer,
        execution_id: str,
        started_at: float,
        *,
        visitor_id: UUID | None,
    ) -> ChatDone:
        """Save the question with the cached answer as a new message, and record its cost: 0."""
        done = await self._save(
            user_id,
            session_id,
            question,
            Message(
                role=MessageRole.ASSISTANT,
                content=cached.content,
                sources=[source.model_dump(mode="json") for source in cached.sources],
                model=cached.model,
            ),
            cached.sources,
            visitor_id=visitor_id,
        )
        await self._record_cache_hit(user_id, cached.model, execution_id, started_at)
        logger.info(
            "question_answered",
            cached=True,
            refused=False,
            sources=len(cached.sources),
            model=cached.model,
            execution_id=execution_id,
            cost_usd="0",
        )
        return done.model_copy(
            update={"cost_usd": Decimal(0), "cost_is_estimate": False, "cached": True}
        )

    async def _record_cache_hit(
        self, user_id: UUID, model: str, execution_id: str, started_at: float
    ) -> None:
        """Write a usage row with the cost 0, so cost reports can count what the cache saved.

        Never raises. The answer is saved already, and a missing row changes no budget.
        """
        try:
            async with self._session_factory() as session:
                await UsageRepository(session).add(
                    UsageLog(
                        user_id=user_id,
                        operation=CACHE_HIT_OPERATION,
                        provider=CACHE_PROVIDER,
                        model=model,  # the model that was not asked
                        input_tokens=0,
                        output_tokens=0,
                        cost_usd=Decimal(0),
                        latency_ms=milliseconds_since(started_at),
                        request_id=execution_id,
                    )
                )
                await session.commit()
        except Exception:
            logger.exception("cache_hit_not_recorded", execution_id=execution_id)

    async def _remember(
        self, user_id: UUID, question: str, llm: LLMService, key: str, message_id: UUID
    ) -> None:
        """Put the answer into the cache, unless the documents changed while it was written.

        The search has read only the indexes that the key names. But PostgreSQL confirms
        each passage, and drops those of a document that stopped being ready in the
        meantime. Then the answer was made from fewer documents than the key names. So the
        key is made again now, and both must be equal.
        """
        now = await self._cache_slot(user_id, question, llm)
        if self._cache is None or now is None or now.key != key:
            logger.info("answer_not_cached", reason="documents_changed")
            return
        await self._cache.put(key, message_id)

    async def answer_with_agent(
        self,
        user_id: UUID,
        question: str,
        session_id: UUID | None,
        model: ModelChoice = "default",
        *,
        web_search: bool = False,
        visitor_id: UUID | None = None,
    ) -> AsyncGenerator[ChatStep | ChatText | AgentDone]:
        """Yield a ChatStep after each tool, the answer in one piece, then AgentDone.

        Use it with aclosing(). Only call it if the user has asked for the agent in this
        question. `user_id` must come from the login token: every tool searches with it.
        `web_search` is the user's yes to the web, for this question only.
        Problems that are known before the first step are raised before the first event.
        """
        # First, and before anything can cost money: is exactly this possible? If not,
        # the user gets an error. Nothing else is done in its place.
        if self._agent is None:
            raise AgentNotAvailableError
        if model != "default":
            raise AgentModelError
        if web_search and not self._web_search:
            raise WebSearchNotAvailableError
        if session_id is not None:
            async with self._session_factory() as session:
                if not await ChatRepository(session).exists(
                    user_id, session_id, visitor_id=visitor_id
                ):
                    raise ChatNotFoundError

        execution_id = uuid4().hex  # never from the client, so it is unique
        result: AgentAnswer | None = None
        steps: list[ChatStep] = []
        run = self._agent.answer(
            user_id, question, web_search=web_search, execution_id=execution_id
        )
        async with aclosing(run) as events:
            async for event in events:
                if isinstance(event, AgentAnswer):
                    result = event
                else:
                    steps.append(to_step(event))
                    yield steps[-1]
        if result is None:
            raise RuntimeError("The agent ended without an answer")

        sources = [to_source(source) for source in sorted(result.sources, key=lambda s: s.number)]
        content = REFUSAL if result.refused else result.text
        answer = Message(
            role=MessageRole.ASSISTANT,
            content=content,
            sources=[source.model_dump(mode="json") for source in sources],
            model=result.model,
            steps=[step.model_dump(mode="json") for step in steps],
            text_removed=result.text_removed,
        )
        chat_id = await self._store(user_id, session_id, question, answer, visitor_id=visitor_id)
        # After saving: the user has paid for the answer, so nothing may stop it now.
        cost, is_estimate = await self._read_cost(user_id, execution_id)
        logger.info(
            "question_answered",
            agent=True,
            report=result.report,
            refused=result.refused,
            sources=len(sources),
            steps=len(steps),
            model=result.model,
            execution_id=execution_id,
            cost_usd=None if cost is None else f"{cost:f}",
        )
        # In one piece: which sentences stay is only known when the whole answer is there.
        yield ChatText(text=content)
        yield AgentDone(
            session_id=chat_id,
            message_id=answer.id,
            refused=result.refused,
            sources=sources,
            cost_usd=cost,
            cost_is_estimate=is_estimate,
            model=result.model,
            report=result.report,
            text_removed=result.text_removed,
        )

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
        *,
        visitor_id: UUID | None,
    ) -> ChatDone:
        chat_id = await self._store(user_id, session_id, question, answer, visitor_id=visitor_id)
        return ChatDone(
            session_id=chat_id,
            message_id=answer.id,
            refused=not sources,
            sources=sources,
            model=answer.model,
            text_removed=answer.text_removed,
        )

    async def _store(
        self,
        user_id: UUID,
        session_id: UUID | None,
        question: str,
        answer: Message,
        *,
        visitor_id: UUID | None,
    ) -> UUID:
        """Save the question and the answer in one transaction. Return the ID of the chat."""
        async with self._session_factory() as session:
            repository = ChatRepository(session)
            if session_id is None:
                title = " ".join(question.split())[:TITLE_LENGTH]
                chat = ChatSession(user_id=user_id, visitor_id=visitor_id, title=title)
                await repository.add(chat)
            elif (
                existing := await repository.lock(user_id, session_id, visitor_id=visitor_id)
            ) is not None:
                chat = existing
            else:
                raise ChatNotFoundError
            asked = Message(session_id=chat.id, role=MessageRole.USER, content=question)
            answer.session_id = chat.id
            await repository.add_messages(chat, asked, answer)
            await session.commit()
        return chat.id
