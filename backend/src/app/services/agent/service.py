"""The loop of the agent: answers one question, and may use tools on the way.

1. Check that the day has money for a run, and list the documents of the user.
2. Ask the model, and offer it the tools. It answers, or it asks for one tool.
3. Check the call, run the tool, and give the result back to the model. Go to 2.
4. If a limit is near, ask one last time. Then only tools that end the run are offered,
   such as the report, so the model must answer or write the report.
5. Let only cited text of the answer through. A report has checked its citations itself.

The limits of a run are in limits.py. Each is checked before the work that could break it,
never after. A model call that was cancelled or took too long is never sent again: its
reservation stays in the usage rows, because OpenAI may still bill it.
"""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from structlog.contextvars import bound_contextvars

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.llm.base import ChatMessage, LLMResult, ToolCall, ToolSpec
from app.llm.pricing import highest_usage
from app.llm.prompts import AGENT, get_prompt
from app.repositories.document import DocumentRepository
from app.services.agent.budget import ReadSpent, RunBudget, RunLimitError, spent_by_execution
from app.services.agent.limits import (
    ANSWER_SECONDS,
    ANSWER_TOKENS,
    MAX_ATTEMPTS,
    MAX_CONTEXT_BYTES,
    MIN_WORK_SECONDS,
    RUN_SECONDS,
)
from app.services.agent.run import AgentRun, DocumentRef, Source
from app.services.agent.tools import MIN_ROOM_BYTES, FinalAnswer, Toolbox, ToolOutcome
from app.services.citations import CitationFilter
from app.services.cost_guard import TooExpensiveError, seconds_until_tomorrow
from app.services.llm import LLMService, milliseconds_since

logger = get_logger(__name__)

OPERATION = "agent"  # the name of the steps in cost reports
MAX_DOCUMENTS = 20
# For the list of documents in the first message. File names can be long.
DOCUMENTS_BYTES = 2_000
# About what the message with a call of the model needs, without the result.
_CALL_BYTES = 300


class AgentTimeoutError(AppError):
    status_code = HTTPStatus.GATEWAY_TIMEOUT
    code = "agent_timeout"

    def __init__(self) -> None:
        super().__init__("The agent took too long. Please try again.")


class AgentBudgetError(AppError):
    """Too little of the day's money is left for a run. Nothing was spent."""

    status_code = HTTPStatus.TOO_MANY_REQUESTS
    code = "agent_budget_too_low"

    def __init__(self) -> None:
        super().__init__(
            "Too little of your daily limit is left for the agent. It starts again at 00:00 UTC."
        )
        self.headers = {"Retry-After": str(seconds_until_tomorrow(datetime.now(UTC)))}


class AgentLimitError(AppError):
    """A limit of the run leaves no way to answer. This should never happen."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "agent_limit_reached"

    def __init__(self) -> None:
        super().__init__("The agent could not finish within its limits. Please ask without it.")


@dataclass(frozen=True)
class AgentStep:
    """One tool that was used. The user sees it while the run goes on."""

    number: int  # from 1
    tool: str  # one of our names, or "unknown"
    ok: bool
    note: str = field(repr=False)  # one line for the user. Can quote a query
    sources: tuple[int, ...] = ()  # the numbers of the sources that this step has shown


@dataclass(frozen=True)
class AgentAnswer:
    """The end of a run."""

    text: str = field(repr=False)  # only cited text. Empty if `refused`. Markdown if `report`
    refused: bool  # nothing was cited, so there is no answer
    sources: tuple[Source, ...]  # the cited ones, in the order of the answer
    steps: tuple[AgentStep, ...]
    model: str
    model_calls: int
    report: bool = False  # the answer is a report that the report tool has written
    # Text without a source was taken out of the end of `text`. A report says that itself.
    text_removed: bool = False


def context_bytes(messages: Sequence[ChatMessage], tools: Sequence[ToolSpec] = ()) -> int:
    """The size of a call as the cost guard counts it: all text of the messages and of
    the tool descriptions, plus a little for each of them. Never fewer than its tokens."""
    return highest_usage(messages, 0, tools=tools).input_tokens


def check_context(messages: Sequence[ChatMessage], tools: Sequence[ToolSpec] = ()) -> None:
    """The last check before a call is paid: is everything that is sent within the limit?

    The loop keeps the size below the limit by itself: it offers tools only if they fit,
    and gives a tool only the room that is left. So this never fails, unless that counting
    has a mistake. Then the call is not made. Raises AgentLimitError.
    """
    size = context_bytes(messages, tools)
    if size > MAX_CONTEXT_BYTES:
        logger.error("agent_context_too_large", size=size, tools=len(tools))
        raise AgentLimitError


def build_messages(
    question: str, documents: Sequence[DocumentRef], more_documents: int
) -> list[ChatMessage]:
    """The rules, and one message with everything that is data.

    JSON puts quotes around each text and escapes those inside it. So a file name cannot
    pretend to be the question or a new message.
    """
    content: dict[str, object] = {
        "question": question,
        "documents": [
            {"name": document.alias, "file": document.filename, "type": document.type.value}
            for document in documents
        ],
    }
    if more_documents:
        content["more_documents"] = more_documents
    return [
        ChatMessage("system", get_prompt(AGENT).render()),
        ChatMessage("user", json.dumps(content, ensure_ascii=False, separators=(",", ":"))),
    ]


def choose_documents(documents: Sequence[DocumentRef]) -> list[DocumentRef]:
    """The first documents whose list fits into DOCUMENTS_BYTES."""
    chosen: list[DocumentRef] = []
    size = 0
    for document in documents:
        size += len(json.dumps({"file": document.filename}, ensure_ascii=False).encode()) + 30
        if size > DOCUMENTS_BYTES:
            break
        chosen.append(document)
    return chosen


class AgentService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        llm: LLMService,
        toolbox: Toolbox,
        *,
        max_cost: Decimal,
        run_seconds: float = RUN_SECONDS,
        answer_seconds: float = ANSWER_SECONDS,
        min_work_seconds: float = MIN_WORK_SECONDS,
    ) -> None:
        self._session_factory = session_factory
        self._llm = llm  # always the default model: the local one cannot use tools
        self._toolbox = toolbox
        self._max_cost = max_cost
        self._run_seconds = run_seconds
        self._answer_seconds = answer_seconds
        self._min_work_seconds = min_work_seconds
        # What the answer reserves if the context is full. Every other call must leave it.
        self._kept_for_answer = llm.highest_cost(MAX_CONTEXT_BYTES, ANSWER_TOKENS, MAX_ATTEMPTS)
        if self._kept_for_answer > max_cost:
            raise ValueError("AGENT_MAX_COST_USD is too low to pay for one answer")

    @property
    def model(self) -> str:
        return self._llm.model

    async def answer(
        self, user_id: UUID, question: str, *, web_search: bool, execution_id: str
    ) -> AsyncGenerator[AgentStep | AgentAnswer]:
        """Yield an AgentStep after each tool, then one AgentAnswer. Use it with aclosing().

        `user_id` must come from the login token. `web_search` is the user's yes for this
        question. `execution_id` marks the usage rows of the run, so it must be new.
        Raises AgentBudgetError, AgentTimeoutError, AgentLimitError, DailyLimitError or
        LLMError. After an error nothing was answered, but calls may have cost money.
        """
        started_at = time.perf_counter()
        clock = asyncio.get_running_loop().time
        deadline = clock() + self._run_seconds
        tools_until = deadline - self._answer_seconds  # then the time for the answer begins

        # A generator shares its context variables with its caller. So the ID is set only
        # while we work, and never while the caller has control: see mark_costs() in chat.py.
        with bound_contextvars(execution_id=execution_id):
            try:
                async with asyncio.timeout_at(deadline):
                    await self._check_day(user_id)
                    documents, more_documents = await self._list_documents(user_id)
            except TimeoutError:
                raise AgentTimeoutError from None
        budget = RunBudget(
            self._read_spent(user_id, execution_id),
            max_cost=self._max_cost,
            kept_for_answer=self._kept_for_answer,
        )
        by_alias = {document.alias: document for document in documents}
        run = AgentRun(user_id, question, by_alias, web_search_allowed=web_search, budget=budget)
        specs = self._toolbox.specs(run)
        # The tools that end the run. The last call offers them too, so their descriptions
        # are counted wherever the room for that call is measured.
        ending = self._toolbox.specs(run, ending_only=True)
        messages = build_messages(question, documents, more_documents)
        if context_bytes(messages, ending) > MAX_CONTEXT_BYTES:
            logger.error("agent_question_too_large", size=context_bytes(messages, ending))
            raise AgentLimitError

        steps: list[AgentStep] = []
        text: str | None = None
        final: FinalAnswer | None = None  # the answer of a tool that ends the run
        gave_up = False  # a step took too long
        while self._may_use_tools(run, messages, specs, ending, tools_until - clock()):
            with bound_contextvars(execution_id=execution_id):
                try:
                    async with asyncio.timeout_at(tools_until):
                        result = await self._ask(run, messages, specs)
                except TimeoutError:
                    logger.warning("agent_step_timed_out", step=len(steps) + 1)
                    gave_up = True
                    break
            if result is None:
                break  # no money for a step: answer now
            if not result.tool_calls:
                text = result.text  # the model has answered
                break
            call = result.tool_calls[0]  # we allow one per step. Any other is dropped
            asked = ChatMessage("assistant", "", tool_calls=(call,))
            empty_result = ChatMessage("tool", "", tool_call_id=call.id)
            # The room is what the answer call can still take. That call sends only the
            # descriptions of the tools that end the run, so only those are counted here.
            # A result that uses this room up ends the steps: _may_use_tools() then sees
            # that all the tools no longer fit.
            room = MAX_CONTEXT_BYTES - context_bytes([*messages, asked, empty_result], ending)
            seconds = tools_until - clock()
            ends_run = self._toolbox.ends_run(call)
            # A tool that ends the run gives nothing back and waits for nothing, so it
            # needs neither room nor time.
            if not ends_run and (room < MIN_ROOM_BYTES or seconds < self._min_work_seconds):
                # The call is not kept either: it can be large, and it has no result.
                logger.warning("agent_tool_skipped", room=room, seconds=round(seconds, 1))
                break
            with bound_contextvars(execution_id=execution_id):
                outcome = await self._toolbox.run(
                    call, run, room, seconds=None if ends_run else seconds
                )
            step = self._step(len(steps) + 1, call, outcome)
            steps.append(step)
            yield step
            if outcome.final is not None:
                final = outcome.final  # the run ends here. Nothing goes back to the model
                break
            told = ChatMessage("tool", outcome.content, tool_call_id=call.id)
            if context_bytes([*messages, asked, told], ending) > MAX_CONTEXT_BYTES:
                # Only after a tool that ends the run was refused while the context was
                # full. Its message does not fit, so the model is asked to answer.
                logger.warning("agent_result_not_kept", room=room)
                break
            messages += [asked, told]

        if text is None and final is None:
            if gave_up and len(run.sources) == 0:
                raise AgentTimeoutError  # there is nothing to answer from
            with bound_contextvars(execution_id=execution_id):
                result = await self._ask_for_answer(run, messages, ending, deadline)
            text = result.text
            # The model may only have chosen a tool that ends the run. Any other call is
            # not carried out: this was the last model call, so nobody could read a result.
            if result.tool_calls and self._toolbox.ends_run(result.tool_calls[0]):
                with bound_contextvars(execution_id=execution_id):
                    outcome = await self._toolbox.run(result.tool_calls[0], run, MAX_CONTEXT_BYTES)
                step = self._step(len(steps) + 1, result.tool_calls[0], outcome)
                steps.append(step)
                yield step
                final = outcome.final
            elif result.tool_calls:
                logger.warning("agent_last_call_asked_for_a_tool")

        text_removed = False
        if final is not None:
            shown, numbers = final.text, list(final.cited)
        else:
            citations = CitationFilter(len(run.sources))
            shown = (citations.feed(text or "") + citations.finish()).strip()
            numbers = citations.cited
            text_removed = citations.dropped
        cited = tuple(run.sources.all()[number - 1] for number in numbers)
        answer = AgentAnswer(
            text=shown if cited else "",
            refused=not cited,
            sources=cited,
            steps=tuple(steps),
            model=self._llm.model,
            model_calls=budget.model_calls,
            report=final is not None and bool(cited),
            text_removed=text_removed and bool(cited),
        )
        # Never the question, the answer or a note: they can quote private documents.
        logger.info(
            "agent_run_finished",
            steps=len(steps),
            tools=[step.tool for step in steps],
            model_calls=budget.model_calls,
            sources_shown=len(run.sources),
            sources_cited=len(cited),
            refused=answer.refused,
            report=answer.report,
            context_bytes=context_bytes(messages),
            duration_ms=milliseconds_since(started_at),
        )
        yield answer

    def _step(self, number: int, call: ToolCall, outcome: ToolOutcome) -> AgentStep:
        return AgentStep(
            number=number,
            tool=self._toolbox.name_of(call),
            ok=outcome.ok,
            note=outcome.note,
            sources=outcome.sources,
        )

    def _may_use_tools(
        self,
        run: AgentRun,
        messages: Sequence[ChatMessage],
        specs: Sequence[ToolSpec],
        ending: Sequence[ToolSpec],
        seconds: float,
    ) -> bool:
        """Is one more step with all tools possible? Money is checked later, in _ask()."""
        return (
            bool(specs)
            and run.budget.model_calls_left > 1  # the last one is for the answer
            and seconds >= self._min_work_seconds
            and context_bytes(messages, specs) <= MAX_CONTEXT_BYTES
            # A step is only worth it if the result of a tool can still fit afterwards.
            and context_bytes(messages, ending) + _CALL_BYTES + MIN_ROOM_BYTES <= MAX_CONTEXT_BYTES
        )

    async def _ask(
        self, run: AgentRun, messages: Sequence[ChatMessage], specs: Sequence[ToolSpec]
    ) -> LLMResult | None:
        """One step: the model may answer or ask for a tool. None if the money for a step,
        on top of the money for the answer, is not there."""
        check_context(messages, specs)
        estimate = self._llm.estimate(messages, ANSWER_TOKENS, specs, max_attempts=MAX_ATTEMPTS)
        try:
            await run.budget.take_model_call(estimate.reserved)
        except RunLimitError:
            return None
        return await self._llm.complete(
            messages,
            operation=OPERATION,
            user_id=run.user_id,
            prompt=get_prompt(AGENT),
            max_output_tokens=ANSWER_TOKENS,
            tools=specs,
            max_attempts=MAX_ATTEMPTS,
        )

    async def _ask_for_answer(
        self,
        run: AgentRun,
        messages: Sequence[ChatMessage],
        ending: Sequence[ToolSpec],
        deadline: float,
    ) -> LLMResult:
        """The last call. It offers only tools that end the run, so whatever the model
        does, the run ends: it answers, or it hands in a report."""
        check_context(messages, ending)
        estimate = self._llm.estimate(messages, ANSWER_TOKENS, ending, max_attempts=MAX_ATTEMPTS)
        try:
            await run.budget.take_model_call(estimate.reserved, is_answer=True)
        except RunLimitError as error:
            # The money and the call were kept for it, so our counting is wrong somewhere.
            logger.error("agent_answer_not_possible", limit=error.limit)
            raise AgentLimitError from None
        try:
            async with asyncio.timeout_at(deadline):
                result = await self._llm.complete(
                    messages,
                    operation=OPERATION,
                    user_id=run.user_id,
                    prompt=get_prompt(AGENT),
                    max_output_tokens=ANSWER_TOKENS,
                    tools=ending,
                    max_attempts=MAX_ATTEMPTS,
                )
        except TimeoutError:
            logger.warning("agent_answer_timed_out")
            raise AgentTimeoutError from None
        return result

    # --- What needs the database. Tests replace these three.

    async def _check_day(self, user_id: UUID) -> None:
        """A run can reserve up to its limit. If the day has that much left, the daily
        limit cannot stop the run halfway, after it has cost money."""
        try:
            await self._llm.check_cost(user_id, self._max_cost)
        except TooExpensiveError:
            raise AgentBudgetError from None

    async def _list_documents(self, user_id: UUID) -> tuple[list[DocumentRef], int]:
        """The documents that get an alias, and how many others the user has."""
        async with self._session_factory() as session:
            rows, total = await DocumentRepository(session).list_ready(user_id, MAX_DOCUMENTS)
        documents = [
            DocumentRef(
                alias=f"D{number}",
                id=row.id,
                filename=row.filename,
                type=row.type,
                file_hash=row.file_hash,
                index_id=row.claim_id,
            )
            for number, row in enumerate(rows, start=1)
            if row.claim_id is not None
        ]
        chosen = choose_documents(documents)
        return chosen, total - len(chosen)

    def _read_spent(self, user_id: UUID, execution_id: str) -> ReadSpent:
        return spent_by_execution(self._session_factory, user_id, execution_id)
