"""Tests for the one place that checks and runs the calls of the model."""

import asyncio
import json
from decimal import Decimal
from typing import Annotated, ClassVar

import pytest
from pydantic import Field
from structlog.contextvars import bound_contextvars

from app.llm.base import LLMError, ToolCall
from app.llm.tracing import LLMTracer
from app.services.agent.budget import RunLimitError
from app.services.agent.run import AgentRun
from app.services.agent.tools import (
    MIN_ROOM_BYTES,
    Arguments,
    Entry,
    Tool,
    Toolbox,
    ToolFailedError,
    ToolOutcome,
    ToolRefusedError,
    number_that_fit,
    size_of,
    to_json,
)
from app.services.cost_guard import DailyLimitError
from app.services.retrieval import SearchUnavailableError
from tests.agent_fakes import PLENTY_OF_ROOM, USER_ID, Spent, make_run
from tests.conftest import ReadLogs
from tests.test_llm_service import FakeLangfuse


class EchoArguments(Arguments):
    text: Annotated[str, Field(min_length=1, max_length=20, description="What to repeat.")]
    times: int = 1


class Echo(Tool[EchoArguments]):
    name = "echo"
    description = "Repeats a text."
    arguments = EchoArguments
    max_per_run = 2
    timeout_seconds: ClassVar[float] = 0.05

    def __init__(self) -> None:
        self.runs: list[EchoArguments] = []
        self.problem: Exception | None = None
        self.seconds = 0.0
        self.offered = True

    def available(self, run: AgentRun) -> bool:
        return self.offered

    async def run(self, arguments: EchoArguments, run: AgentRun, room: int) -> ToolOutcome:
        self.runs.append(arguments)
        await asyncio.sleep(self.seconds)
        if self.problem:
            raise self.problem
        content = to_json({"echo": arguments.text * arguments.times})
        return ToolOutcome(content, True, "Repeated it.", (1,))


def call(arguments: str = '{"text": "private words"}', name: str = "echo") -> ToolCall:
    return ToolCall("call_1", name, arguments)


def message(outcome: ToolOutcome) -> str:
    assert not outcome.ok
    assert outcome.sources == ()
    error = json.loads(outcome.content)["error"]
    assert isinstance(error, str)
    assert outcome.note  # the user gets a sentence of their own
    return error


def test_model_is_told_exactly_what_the_arguments_class_accepts() -> None:
    [spec] = Toolbox([Echo()]).specs(make_run())

    assert (spec.name, spec.description) == ("echo", "Repeats a text.")
    assert spec.parameters == {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "text": {
                "type": "string",
                "minLength": 1,
                "maxLength": 20,
                "description": "What to repeat.",
            },
            "times": {"type": "integer", "default": 1},
        },
        "required": ["text"],
    }


async def test_valid_call_is_carried_out_and_counted() -> None:
    echo, run = Echo(), make_run()

    outcome = await Toolbox([echo]).run(call('{"text": " hi ", "times": 2}'), run, PLENTY_OF_ROOM)

    assert outcome == ToolOutcome('{"echo":"hihi"}', True, "Repeated it.", (1,))
    assert echo.runs == [EchoArguments(text="hi", times=2)]  # spaces at the ends are removed
    assert run.tool_runs == {"echo": 1}


@pytest.mark.parametrize(
    ("arguments", "name", "expected"),
    [
        ('{"text": "hi"}', "delete_documents", "no such tool"),
        ('{"text": "hi"}', "", "no such tool"),
        ('{"text": ', "echo", "not valid"),  # broken JSON
        ("[]", "echo", "not valid"),
        ('{"text": "hi", "user_id": "another user"}', "echo", "user_id"),  # unknown field
        ('{"times": 2}', "echo", "text"),  # missing
        ('{"text": 5}', "echo", "text"),  # a number is not a text
        ('{"text": "hi", "times": "2"}', "echo", "times"),  # and a text is not a number
        ('{"text": ""}', "echo", "text"),
        ('{"text": "' + "x" * 21 + '"}', "echo", "text"),  # too long
    ],
)
async def test_call_that_does_not_fit_is_refused_and_nothing_runs(
    arguments: str, name: str, expected: str
) -> None:
    echo, run = Echo(), make_run()

    outcome = await Toolbox([echo]).run(call(arguments, name), run, PLENTY_OF_ROOM)

    assert expected in message(outcome)
    assert echo.runs == []
    assert run.tool_runs == {}


async def test_tool_that_is_not_offered_cannot_be_called() -> None:
    echo, run = Echo(), make_run()
    echo.offered = False
    toolbox = Toolbox([echo])

    assert toolbox.specs(run) == []
    assert "no such tool" in message(await toolbox.run(call(), run, PLENTY_OF_ROOM))
    assert echo.runs == []


async def test_message_about_wrong_arguments_does_not_repeat_them() -> None:
    outcome = await Toolbox([Echo()]).run(
        call('{"text": "secret words that are too long"}'), make_run(), PLENTY_OF_ROOM
    )

    assert "secret" not in message(outcome)


async def test_same_call_is_made_only_once() -> None:
    echo, run = Echo(), make_run()
    toolbox = Toolbox([echo])
    await toolbox.run(call('{"text": "hi"}'), run, PLENTY_OF_ROOM)

    # Written in another way, but the same call.
    outcome = await toolbox.run(call('{"times": 1, "text": "hi "}'), run, PLENTY_OF_ROOM)

    assert "made this call already" in message(outcome)
    assert len(echo.runs) == 1


async def test_tool_has_a_limit_per_run() -> None:
    echo, run = Echo(), make_run()
    toolbox = Toolbox([echo])
    for text in ("one", "two"):
        assert (await toolbox.run(call(json.dumps({"text": text})), run, PLENTY_OF_ROOM)).ok

    outcome = await toolbox.run(call('{"text": "three"}'), run, PLENTY_OF_ROOM)

    assert "2 times per question" in message(outcome)
    assert len(echo.runs) == 2


async def test_refused_call_does_not_count_so_the_model_can_correct_it() -> None:
    echo, run = Echo(), make_run()
    echo.problem = ToolRefusedError("Use other words.", note="Not allowed.")
    toolbox = Toolbox([echo])

    assert message(await toolbox.run(call(), run, PLENTY_OF_ROOM)) == "Use other words."
    assert run.tool_runs == {}

    echo.problem = None
    assert (await toolbox.run(call(), run, PLENTY_OF_ROOM)).ok  # the same call works now


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        (ToolFailedError("The document cannot be read.", note="x"), "The document cannot be read."),
        (RunLimitError("cost"), "no budget left"),
        (RunLimitError("model_calls"), "no budget left"),
        (LLMError("An error text for users.", uncertain_attempts=1), "The tool failed."),
        (SearchUnavailableError(), "The tool failed."),
    ],
)
async def test_failed_tool_counts_and_the_run_goes_on(problem: Exception, expected: str) -> None:
    echo, run = Echo(), make_run()
    echo.problem = problem

    outcome = await Toolbox([echo]).run(call(), run, PLENTY_OF_ROOM)

    assert expected in message(outcome)
    assert "for users" not in message(outcome)
    assert run.tool_runs == {"echo": 1}


async def test_slow_tool_is_stopped() -> None:
    echo, run = Echo(), make_run()
    echo.seconds = 5

    outcome = await Toolbox([echo]).run(call(), run, PLENTY_OF_ROOM)

    assert "took too long" in message(outcome)
    assert run.tool_runs == {"echo": 1}


async def test_daily_limit_of_the_user_ends_the_run() -> None:
    echo = Echo()
    echo.problem = DailyLimitError()

    with pytest.raises(DailyLimitError):
        await Toolbox([echo]).run(call(), make_run(), PLENTY_OF_ROOM)


async def test_result_that_does_not_fit_is_never_cut(read_logs: ReadLogs) -> None:
    echo, run = Echo(), make_run()

    outcome = await Toolbox([echo]).run(call('{"text": "x", "times": 900}'), run, 800)

    assert "did not fit" in message(outcome)
    assert "xxx" not in outcome.content
    assert size_of(outcome.content) <= MIN_ROOM_BYTES
    assert any(line["event"] == "agent_result_too_large" for line in read_logs())


async def test_without_room_for_a_result_no_tool_runs() -> None:
    echo = Echo()

    outcome = await Toolbox([echo]).run(call(), make_run(), MIN_ROOM_BYTES - 1)

    assert "no room left" in message(outcome)
    assert echo.runs == []


async def test_every_message_about_a_problem_fits_into_the_least_room() -> None:
    echo, run = Echo(), make_run()
    echo.problem = ToolFailedError("x", note="x")
    toolbox = Toolbox([echo])
    outcomes = [
        await toolbox.run(call(name="nothing"), run, MIN_ROOM_BYTES),
        await toolbox.run(call('{"a": 1, "b": 2, "c": 3, "d": 4}'), run, MIN_ROOM_BYTES),
        await toolbox.run(call('{"text": "one"}'), run, MIN_ROOM_BYTES),
        await toolbox.run(call('{"text": "one"}'), run, MIN_ROOM_BYTES),
        await toolbox.run(call('{"text": "two"}'), run, MIN_ROOM_BYTES),
        await toolbox.run(call('{"text": "three"}'), run, MIN_ROOM_BYTES),
    ]

    assert all(size_of(outcome.content) <= MIN_ROOM_BYTES for outcome in outcomes)
    assert "agent_result_too_large" not in str([message(outcome) for outcome in outcomes])


async def test_logs_name_the_tool_but_never_arguments_or_results(read_logs: ReadLogs) -> None:
    toolbox, run = Toolbox([Echo()]), make_run()

    await toolbox.run(call('{"text": "private words"}'), run, PLENTY_OF_ROOM)
    await toolbox.run(call('{"text": "private words"}', "private_tool_name"), run, PLENTY_OF_ROOM)

    lines = [line for line in read_logs() if line["event"] == "agent_tool_finished"]
    assert [(line["tool"], line["ok"], line["reason"]) for line in lines] == [
        ("echo", True, "done"),
        ("unknown", False, "unknown"),  # the model chose this name, so it is not logged
    ]
    assert lines[0]["result_bytes"] == len('{"echo":"private words"}')
    assert "private" not in str(lines)


def test_two_tools_cannot_have_the_same_name() -> None:
    with pytest.raises(ValueError, match="same name"):
        Toolbox([Echo(), Echo()])


def test_budget_of_a_run_starts_with_all_model_calls() -> None:
    run = make_run(spent=Spent("0.001"))

    assert run.budget.model_calls_left == 5
    assert Decimal("0.001") == Spent("0.001").value


def wrap(entries: list[Entry], left_out: int) -> Entry:
    return {"items": entries, "left_out": left_out}


def make_entry(text: str, number: int) -> Entry:
    return {"source": number, "text": text}


@pytest.mark.parametrize("room", [0, 30, 59, 60, 87, 88, 115, 116, 10_000])
def test_only_whole_items_are_taken_and_the_result_always_fits(room: int) -> None:
    items = ["ä" * 10, "b" * 10, "c" * 10]

    count = number_that_fit(items, room, make_entry, wrap)

    entries = [make_entry(item, number) for number, item in enumerate(items[:count], start=1)]
    real = to_json(wrap(entries, len(items) - count))
    assert count == 0 or size_of(real) <= room
    # The next item would not have fitted, even with the longest number of a source.
    if count < len(items):
        longer = [make_entry(item, 999) for item in items[: count + 1]]
        assert size_of(to_json(wrap(longer, len(items) - count - 1))) > room


# --- Time from the run, names and traces (step 8.1c)


class PatientEcho(Echo):
    timeout_seconds: ClassVar[float] = 5.0


async def test_run_can_give_a_tool_less_time_than_the_tool_allows_itself() -> None:
    echo, run = PatientEcho(), make_run()
    echo.seconds = 0.2
    toolbox = Toolbox([echo])

    assert (await toolbox.run(call('{"text": "a"}'), run, PLENTY_OF_ROOM, seconds=5)).ok
    outcome = await toolbox.run(call('{"text": "b"}'), run, PLENTY_OF_ROOM, seconds=0.01)

    assert "took too long" in message(outcome)
    assert run.tool_runs == {"echo": 2}  # the one that was stopped counts too


async def test_tool_that_is_cancelled_from_outside_is_not_turned_into_a_result() -> None:
    echo, run = PatientEcho(), make_run()
    echo.seconds = 5
    task = asyncio.create_task(Toolbox([echo]).run(call(), run, PLENTY_OF_ROOM))
    await asyncio.sleep(0.05)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(echo.runs) == 1


def test_name_that_the_model_made_up_is_never_shown() -> None:
    toolbox = Toolbox([Echo()])

    assert toolbox.name_of(call(name="echo")) == "echo"
    assert toolbox.name_of(call(name="<script>alert(1)</script>")) == "unknown"


async def test_trace_of_a_tool_has_its_name_and_outcome_but_no_content() -> None:
    langfuse = FakeLangfuse()
    toolbox = Toolbox([Echo()], LLMTracer(langfuse.client, capture_content=True))

    with bound_contextvars(execution_id="run-1"):
        await toolbox.run(call('{"text": "private words"}'), make_run(), PLENTY_OF_ROOM)

    trace = langfuse.read_one()
    assert trace["name"] == "echo"
    text = str(trace)
    for expected in ("tool", "done", "run-1", str(USER_ID)):
        assert expected in text
    assert "private" not in text


# --- What the user sees of a step (step 8.1d)

CANARY = "canary-84000"  # stands for something the model wrote, or copied from a document


@pytest.mark.parametrize(
    ("made_call", "expected"),
    [
        (call(name=CANARY), "A tool was asked for that does not exist. Nothing was done."),
        (call(f'{{"{CANARY}": 1}}'), "The request to this tool was not valid. Nothing was done."),
        (call(f'{{"text": 5, "x": "{CANARY}"}}'), "The request to this tool was not valid."),
        (call(f"not JSON {CANARY}"), "The request to this tool was not valid. Nothing was done."),
    ],
)
async def test_note_for_the_user_never_repeats_what_the_model_wrote(
    made_call: ToolCall, expected: str
) -> None:
    outcome = await Toolbox([Echo()]).run(made_call, make_run(), PLENTY_OF_ROOM)

    assert not outcome.ok
    assert outcome.note.startswith(expected)
    assert CANARY not in outcome.note


async def test_tool_tells_the_model_and_the_user_different_things() -> None:
    echo = Echo()
    echo.problem = ToolRefusedError(f"Drop the word {CANARY}.", note="The step was not allowed.")

    outcome = await Toolbox([echo]).run(call(), make_run(), PLENTY_OF_ROOM)

    assert message(outcome) == f"Drop the word {CANARY}."  # so the model can correct itself
    assert outcome.note == "The step was not allowed."


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        (RunLimitError("cost"), "The budget of this question did not allow this step."),
        (LLMError(f"text of another system {CANARY}", uncertain_attempts=0), "The tool failed."),
        (SearchUnavailableError(), "The tool failed."),
    ],
)
async def test_note_of_a_failed_tool_is_one_of_our_own_sentences(
    problem: Exception, expected: str
) -> None:
    echo = Echo()
    echo.problem = problem

    outcome = await Toolbox([echo]).run(call(), make_run(), PLENTY_OF_ROOM)

    assert outcome.note == expected
