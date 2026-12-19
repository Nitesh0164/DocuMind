"""What all tools of the agent share, and the one place that runs them.

A call of a tool is text that a model wrote. The model has read documents and web pages
that anybody could have written, so its call is checked like input from a stranger:

1. The name must be one of our tools, and the tool must be offered in this run.
2. The arguments must fit the tool exactly. Unknown fields are refused.
3. The same call is not made twice, and each tool has a limit per run.
4. The tool gets a time limit, and its result must fit into the room that is left.

Whatever goes wrong, the model gets a short message and the run goes on. Only the daily
limit of the user ends the run.
"""

import asyncio
import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.logging import get_logger
from app.llm.base import LLMError, ToolCall, ToolSpec
from app.llm.tracing import LLMTracer
from app.services.agent.budget import RunLimitError
from app.services.agent.limits import TOOL_TIMEOUT_SECONDS
from app.services.agent.run import MAX_SOURCES, AgentRun
from app.services.llm import milliseconds_since
from app.services.retrieval import SearchUnavailableError

logger = get_logger(__name__)

# The least room that a result needs: enough for every message about a problem.
MIN_ROOM_BYTES = 400


class Arguments(BaseModel):
    """What the model may send to a tool. Each tool has a subclass."""

    # forbid: a field that we do not know is an error, not something to ignore.
    # strict: "5" is not accepted where a number is expected.
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, str_strip_whitespace=True)


A = TypeVar("A", bound=Arguments)


class ToolProblemError(Exception):
    """A tool could not do what was asked. It needs two texts, because two readers get one.

    `message` is for the model. It may name what was wrong with the call, so that the model
    can correct it. `note` is for the user. It must hold nothing that the model wrote: the
    model may have copied it from a document or a web page, or been told to write it.
    Neither holds the error text of another system.
    """

    def __init__(self, message: str, *, note: str) -> None:
        super().__init__(message)
        self.note = note


class ToolRefusedError(ToolProblemError):
    """The call was not carried out, so it does not count."""


class ToolFailedError(ToolProblemError):
    """The tool has started its work and could not finish it."""


@dataclass(frozen=True)
class FinalAnswer:
    """An answer that a tool has made, such as a report. Then the run ends with it.

    The tool has checked the citations itself, so the text is shown as it is.
    """

    text: str = field(repr=False)
    cited: tuple[int, ...]  # the numbers of the sources in it. Never empty


@dataclass(frozen=True)
class ToolOutcome:
    content: str = field(repr=False)  # JSON for the model. Can quote private documents
    ok: bool
    # One line for the user, who sees each step. Written by our code: it never repeats
    # the arguments of the model. It can hold a count or the name of the user's own file.
    note: str = field(repr=False)
    sources: tuple[int, ...] = ()  # the numbers of the sources that this step has shown
    final: FinalAnswer | None = None  # only from a tool that ends the run


class Tool(Generic[A]):
    """A subclass sets the four names and writes run()."""

    name: ClassVar[str]
    description: ClassVar[str]  # tells the model when to use the tool
    arguments: type[A]
    max_per_run: ClassVar[int]
    timeout_seconds: ClassVar[float] = TOOL_TIMEOUT_SECONDS
    # True: if the tool works, its outcome is the answer of the run, and nothing is given
    # back to the model. So it needs no room, and it can be offered with the last call.
    ends_run: ClassVar[bool] = False

    def spec(self) -> ToolSpec:
        """What the model is told. The JSON Schema comes from the same class that checks
        the arguments later, so the two cannot differ."""
        return ToolSpec(self.name, self.description, _without_titles(self.arguments))

    def available(self, run: AgentRun) -> bool:
        """Is the tool offered in this run?"""
        return True

    async def run(self, arguments: A, run: AgentRun, room: int) -> ToolOutcome:
        """Do the work. The content of the outcome may have at most `room` bytes.

        Raises ToolRefusedError or ToolFailedError. A text that does not fit is left out as
        a whole and counted in the result, never cut without saying so.
        """
        raise NotImplementedError


def _without_titles(arguments: type[Arguments]) -> dict[str, Any]:
    """Pydantic adds a title to everything. The model does not need them, and pays for them."""
    schema = arguments.model_json_schema()
    schema.pop("title", None)
    for field_schema in schema.get("properties", {}).values():
        field_schema.pop("title", None)
    return schema


def to_json(value: Mapping[str, object]) -> str:
    """Compact, and letters such as "ü" stay as they are: both save room."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def size_of(content: str) -> int:
    return len(content.encode())


T = TypeVar("T")
Entry = dict[str, object]


def number_that_fit(
    items: Sequence[T],
    room: int,
    make_entry: Callable[[T, int], Entry],
    wrap: Callable[[list[Entry], int], Mapping[str, object]],
) -> int:
    """How many of the items, from the first one, fit into `room` bytes.

    `make_entry` gets an item and the number of its source. `wrap` gets the entries and how
    many items were left out, and returns the whole result. Here every item gets the longest
    number, so the real result can only be smaller.
    """
    count = 0
    for wanted in range(1, len(items) + 1):
        entries = [make_entry(item, MAX_SOURCES) for item in items[:wanted]]
        if size_of(to_json(wrap(entries, len(items) - wanted))) > room:
            break
        count = wanted
    return count


def _problem(message: str, note: str) -> ToolOutcome:
    """`message` tells the model what to do next. `note` tells the user what happened."""
    return ToolOutcome(to_json({"error": message}), ok=False, note=note)


def _describe(error: ValidationError) -> str:
    """Which arguments are wrong, without repeating what the model sent."""
    problems = [
        f"{'.'.join(str(part) for part in problem['loc']) or 'arguments'}: {problem['msg']}"
        for problem in error.errors(include_input=False, include_url=False)[:3]
    ]
    return "The arguments are not valid. " + "; ".join(problems)


UNKNOWN_TOOL = "unknown"


class Toolbox:
    def __init__(self, tools: Sequence[Tool[Any]], tracer: LLMTracer | None = None) -> None:
        self._tools = {tool.name: tool for tool in tools}
        if len(self._tools) != len(tools):
            raise ValueError("Two tools have the same name")
        self._tracer = tracer

    def name_of(self, call: ToolCall) -> str:
        """The name for logs and for the user. A name that the model made up is not shown."""
        return call.name if call.name in self._tools else UNKNOWN_TOOL

    def specs(self, run: AgentRun, *, ending_only: bool = False) -> list[ToolSpec]:
        """The tools that the model is told about in this run.

        `ending_only`: just those that end the run. They are offered with the last call too.
        """
        return [
            tool.spec()
            for tool in self._tools.values()
            if tool.available(run) and (tool.ends_run or not ending_only)
        ]

    def ends_run(self, call: ToolCall) -> bool:
        tool = self._tools.get(call.name)
        return tool is not None and tool.ends_run

    async def run(
        self, call: ToolCall, run: AgentRun, room: int, *, seconds: float | None = None
    ) -> ToolOutcome:
        """Check the call and carry it out. Never raises for something the model did.

        `seconds` is the time that the run still has for tools. Without it, only the time
        limit of the tool counts. Raises DailyLimitError: then no further call can work.
        If the caller is cancelled, the error goes on to it, and nothing is tried again.
        """
        started_at = time.perf_counter()
        name = self.name_of(call)
        trace = self._tracer.start_tool(name, user_id=run.user_id) if self._tracer else None
        try:
            outcome, reason = await self._run(call, run, room, seconds)
        except BaseException as error:  # also when the user leaves
            if trace:
                trace.fail(type(error).__name__)
            raise
        if outcome.final is None and size_of(outcome.content) > room:
            # A mistake in the tool. Nothing is cut: the model is told that it got nothing.
            logger.error("agent_result_too_large", tool=name, room=room)
            outcome = _problem(
                "The result did not fit. Answer with what you have.",
                "The result was too large and was not read.",
            )
            reason = "size"
        if not outcome.ok:
            run.failed_steps += 1
        # Never the arguments or the result: both can quote private documents.
        if trace:
            trace.finish_tool(
                ok=outcome.ok,
                reason=reason,
                result_bytes=size_of(outcome.content),
                sources=len(outcome.sources),
            )
        logger.info(
            "agent_tool_finished",
            tool=name,
            ok=outcome.ok,
            reason=reason,
            result_bytes=size_of(outcome.content),
            sources=len(outcome.sources),
            duration_ms=milliseconds_since(started_at),
        )
        return outcome

    async def _run(
        self, call: ToolCall, run: AgentRun, room: int, seconds: float | None
    ) -> tuple[ToolOutcome, str]:
        """Return the outcome and, for the log, why it is what it is."""
        tool = self._tools.get(call.name)
        if tool is None or not tool.available(run):
            return _problem(
                "There is no such tool. Use only the tools you were given.",
                "A tool was asked for that does not exist. Nothing was done.",
            ), "unknown"
        try:
            arguments = tool.arguments.model_validate_json(call.arguments)
        except ValidationError as error:
            # Only the model learns which fields were wrong: it chose their names itself.
            return _problem(
                _describe(error), "The request to this tool was not valid. Nothing was done."
            ), "arguments"
        key = (tool.name, arguments.model_dump_json())
        if key in run.calls_made:
            return _problem(
                "You have made this call already. Use the result you got.",
                "The same step was asked for again, so it was skipped.",
            ), "repeated"
        if run.tool_runs.get(tool.name, 0) >= tool.max_per_run:
            return _problem(
                f"{tool.name} can be used {tool.max_per_run} times per question, and that"
                " is used up. Answer with what you have.",
                f"This tool can be used {tool.max_per_run} times per question, and that is"
                " used up.",
            ), "tool_limit"
        if room < MIN_ROOM_BYTES and not tool.ends_run:
            return _problem(
                "There is no room left for a result. Answer with what you have.",
                "There was no room left to read more.",
            ), "room"

        limit = tool.timeout_seconds if seconds is None else min(tool.timeout_seconds, seconds)
        try:
            async with asyncio.timeout(limit):
                outcome = await tool.run(arguments, run, room)
        except ToolRefusedError as error:
            # Not counted: the model may correct it.
            return _problem(str(error), error.note), "refused"
        except ToolFailedError as error:
            outcome, reason = _problem(str(error), error.note), "failed"
        except RunLimitError as error:
            outcome = _problem(
                "There is no budget left for this tool. Answer with what you have.",
                "The budget of this question did not allow this step.",
            )
            reason = f"run_limit_{error.limit}"
        except TimeoutError:
            outcome = _problem(
                "The tool took too long. Do not try it again.",
                "The tool took too long and was stopped.",
            )
            reason = "timeout"
        except (LLMError, SearchUnavailableError) as error:
            # Their messages are written for users. The model gets a neutral one.
            outcome = _problem("The tool failed. Do not try it again.", "The tool failed.")
            reason = type(error).__name__
        else:
            reason = "done"
        run.calls_made.add(key)
        run.tool_runs[tool.name] = run.tool_runs.get(tool.name, 0) + 1
        return outcome, reason
