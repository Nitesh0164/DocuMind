"""Tests for the tools that read the user's documents. OpenAI is a fake."""

import json
from dataclasses import replace
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from app.llm.base import ChatMessage, ToolCall
from app.llm.pricing import PRICES, charge_for, highest_usage
from app.llm.prompts import SUMMARIZE_DOCUMENT, get_prompt
from app.services.agent.document_tools import (
    SUMMARY_INPUT_BYTES,
    SUMMARY_ROOM_BYTES,
    SearchDocuments,
    SummarizeDocument,
)
from app.services.agent.run import AgentRun, DocumentRef, Source
from app.services.agent.tools import Toolbox, ToolOutcome, size_of
from app.services.cost_guard import DailyLimitError
from app.services.llm import LLMService
from app.services.retrieval import SearchUnavailableError
from tests.agent_fakes import (
    PLENTY_OF_ROOM,
    USER_ID,
    FakeRetrieval,
    FakeTexts,
    FakeVectors,
    Spent,
    document,
    make_run,
    passage,
)
from tests.conftest import ReadLogs
from tests.llm_fakes import ANSWER, FakeOpenAI, answer, error
from tests.test_llm_service import NO_TRACING, FakeGuard

CONTRACT = document(1, "contract.pdf")


def search_call(query: str = "notice period") -> ToolCall:
    return ToolCall("call_1", "search_documents", json.dumps({"query": query}))


def summary_call(alias: str = "D1") -> ToolCall:
    return ToolCall("call_1", "summarize_document", json.dumps({"document": alias}))


def read(outcome: ToolOutcome) -> Any:  # noqa: ANN401
    return json.loads(outcome.content)


# --- search_documents


async def test_search_returns_numbered_passages_of_this_user() -> None:
    first = passage("The notice period is three months.", page=4, of=CONTRACT)
    second = passage("A video about the contract.", page=None)
    retrieval = FakeRetrieval(first, second)
    run = make_run(documents=[CONTRACT])

    outcome = await Toolbox([SearchDocuments(retrieval)]).run(search_call(), run, PLENTY_OF_ROOM)

    assert retrieval.searches == [(USER_ID, "notice period")]  # the user of the run
    assert read(outcome) == {
        "passages": [
            {"source": 1, "document": "D1", "page": 4, "text": first.text},
            # Not in the list of the run, so it has no alias. And it has no page.
            {"source": 2, "document": "other.pdf", "text": second.text},
        ]
    }
    assert (outcome.ok, outcome.sources) == (True, (1, 2))
    assert outcome.note == "Found 2 passages in your documents."
    assert run.sources.all()[0] == Source(
        1,
        "passage",
        document_id=CONTRACT.id,
        chunk_id=first.chunk_id,
        filename="contract.pdf",
        type=first.type,
        page=4,
    )


async def test_passage_of_a_video_tells_the_model_where_in_the_video_it_is() -> None:
    """Without the second, an answer could cite the video but not the moment."""
    spoken = replace(passage("A cat jumps.", page=None), start_seconds=64.6, end_seconds=94.6)
    run = make_run()

    outcome = await Toolbox([SearchDocuments(FakeRetrieval(spoken))]).run(
        search_call(), run, PLENTY_OF_ROOM
    )

    assert read(outcome) == {
        "passages": [{"source": 1, "document": "other.pdf", "second": 65, "text": spoken.text}]
    }


async def test_passage_that_is_found_again_keeps_its_number() -> None:
    first, second, third = (passage(text) for text in ("one", "two", "three"))
    retrieval = FakeRetrieval(first, second)
    run = make_run()
    toolbox = Toolbox([SearchDocuments(retrieval)])
    await toolbox.run(search_call("a"), run, PLENTY_OF_ROOM)
    retrieval.passages = [third, first]

    outcome = await toolbox.run(search_call("b"), run, PLENTY_OF_ROOM)

    assert [entry["source"] for entry in read(outcome)["passages"]] == [3, 1]
    assert len(run.sources) == 3


async def test_passages_without_room_are_left_out_whole_and_the_model_is_told() -> None:
    passages = [passage(f"{number} " + "word " * 100) for number in range(5)]
    run = make_run()

    outcome = await Toolbox([SearchDocuments(FakeRetrieval(*passages))]).run(
        search_call(), run, 1500
    )

    result = read(outcome)
    assert [entry["text"] for entry in result["passages"]] == [passages[0].text, passages[1].text]
    assert result["left_out"] == 3
    assert run.not_read == 3  # a report of this run will say so
    assert "3 more passages were found" in result["note"]
    assert size_of(outcome.content) <= 1500
    assert outcome.note == (
        "Found 2 passages in your documents. 3 more did not fit and were not read."
    )
    # What the model has not seen is no source, so the answer cannot cite it.
    assert len(run.sources) == 2
    assert outcome.sources == (1, 2)


async def test_if_no_passage_fits_the_search_fails_and_says_why() -> None:
    run = make_run()
    retrieval = FakeRetrieval(passage("word " * 200), passage("more"))

    outcome = await Toolbox([SearchDocuments(retrieval)]).run(search_call(), run, 500)

    assert not outcome.ok
    assert "2 passages were found, but there is no room left" in read(outcome)["error"]
    assert len(run.sources) == 0


async def test_search_that_finds_nothing_is_not_an_error() -> None:
    outcome = await Toolbox([SearchDocuments(FakeRetrieval())]).run(
        search_call(), make_run(), PLENTY_OF_ROOM
    )

    assert outcome.ok
    assert read(outcome) == {"passages": [], "note": "Nothing in the documents fits this query."}


async def test_search_is_not_started_without_money_for_its_embedding() -> None:
    retrieval = FakeRetrieval(passage("text"))
    run = make_run(spent=Spent("0.004999"))  # 0.000006 more would touch the answer's money

    outcome = await Toolbox([SearchDocuments(retrieval)]).run(search_call(), run, PLENTY_OF_ROOM)

    assert "no budget left" in read(outcome)["error"]
    assert retrieval.searches == []


@pytest.mark.parametrize(
    "arguments",
    ['{"query": ""}', json.dumps({"query": "x" * 301}), '{"query": "a", "owner_id": "b"}'],
)
async def test_search_refuses_arguments_that_do_not_fit(arguments: str) -> None:
    retrieval = FakeRetrieval(passage("text"))

    outcome = await Toolbox([SearchDocuments(retrieval)]).run(
        ToolCall("call_1", "search_documents", arguments), make_run(), PLENTY_OF_ROOM
    )

    assert not outcome.ok
    assert retrieval.searches == []


async def test_failed_search_does_not_end_the_run_but_the_daily_limit_does() -> None:
    retrieval = FakeRetrieval()
    toolbox = Toolbox([SearchDocuments(retrieval)])
    retrieval.problem = SearchUnavailableError()

    outcome = await toolbox.run(search_call(), make_run(), PLENTY_OF_ROOM)
    assert read(outcome) == {"error": "The tool failed. Do not try it again."}

    retrieval.problem = DailyLimitError()
    with pytest.raises(DailyLimitError):
        await toolbox.run(search_call(), make_run(), PLENTY_OF_ROOM)


# --- summarize_document


class World:
    """A summary tool with everything around it."""

    def __init__(self, *replies: Any, owner: Any = USER_ID) -> None:  # noqa: ANN401
        self.openai = FakeOpenAI(*replies)
        self.guard = FakeGuard()
        self.vectors = FakeVectors()
        self.texts = FakeTexts()
        self.llm = LLMService(self.openai.provider(), NO_TRACING, self.guard)
        self.tool = SummarizeDocument(self.vectors, self.texts, self.llm)
        self.toolbox = Toolbox([self.tool])
        self.add(CONTRACT, "Part one.", "Part two.", owner=owner)

    def add(self, document: DocumentRef, *texts: str, owner: Any = USER_ID) -> None:  # noqa: ANN401
        self.vectors.add(owner, document, *texts)
        self.texts.owners[document.id] = owner

    async def run(
        self, run: AgentRun, alias: str = "D1", room: int = PLENTY_OF_ROOM
    ) -> ToolOutcome:
        return await self.toolbox.run(summary_call(alias), run, room)


async def test_summary_is_one_model_call_with_two_attempts_inside_the_limits_of_the_run() -> None:
    world = World(answer())
    run = make_run(documents=[CONTRACT])

    outcome = await world.run(run)

    assert read(outcome) == {"source": 1, "document": "D1", "summary": ANSWER}
    assert (outcome.ok, outcome.sources, outcome.note) == (True, (1,), "Summarized contract.pdf.")
    [request] = world.openai.requests
    system, user = request["messages"]
    assert system["content"] == get_prompt(SUMMARIZE_DOCUMENT).render()
    assert json.loads(user["content"]) == {
        "filename": "contract.pdf",
        "parts": ["Part one.", "Part two."],
        "parts_in_document": 2,
    }
    assert request["max_completion_tokens"] == 400
    assert "tools" not in request  # the summary itself can call nothing
    # Money for two attempts was reserved, not for three.
    messages = [ChatMessage("system", system["content"]), ChatMessage("user", user["content"])]
    highest = charge_for(PRICES["gpt-6-luna"], highest_usage(messages, 400))
    assert world.guard.reserved == highest.times(2)
    assert highest.times(2).cost < Decimal("0.005")  # it leaves the money for the answer
    assert run.budget.model_calls == 1  # it counts like a step of the loop
    assert run.sources.all() == (
        Source(1, "summary", document_id=CONTRACT.id, filename="contract.pdf", type=CONTRACT.type),
    )


async def test_summary_is_paid_once_and_then_reused(read_logs: ReadLogs) -> None:
    world = World(answer())
    await world.run(make_run(documents=[CONTRACT]))
    later = make_run(documents=[CONTRACT])

    outcome = await world.run(later)

    assert read(outcome)["summary"] == ANSWER
    assert len(world.openai.requests) == 1
    assert later.budget.model_calls == 0  # a kept summary uses no model call
    [(document_id, key)] = world.texts.saved
    assert document_id == CONTRACT.id
    assert (key.model, key.prompt) == ("gpt-6-luna", "summarize_document@1")
    assert any(line["event"] == "summary_reused" for line in read_logs())


async def test_summary_of_another_file_text_or_user_is_never_reused() -> None:
    world = World(answer(), answer(), answer(), answer())
    await world.run(make_run(documents=[CONTRACT]))

    # The same document row, but the file has another checksum.
    changed = DocumentRef(
        "D1", CONTRACT.id, "contract.pdf", CONTRACT.type, "b" * 64, CONTRACT.index_id
    )
    await world.run(make_run(documents=[changed]))
    # The same file, but it was read into other parts.
    world.vectors.add(USER_ID, CONTRACT, "Part one.", "Part 2.")
    await world.run(make_run(documents=[CONTRACT]))
    # A summary that is kept for a document of somebody else.
    world.texts.owners[CONTRACT.id] = uuid4()
    await world.run(make_run(documents=[CONTRACT]))

    assert len(world.openai.requests) == 4
    assert len({key.input_hash for _, key in world.texts.saved}) == 3


async def test_document_of_another_user_cannot_be_read_even_with_its_real_ids() -> None:
    stranger = uuid4()
    world = World(answer(), owner=stranger)
    run = make_run(documents=[CONTRACT])  # the run of USER_ID, with a document it does not own

    outcome = await world.run(run)

    assert read(outcome) == {"error": "This document cannot be summarized."}
    assert world.openai.requests == []


async def test_document_that_was_deleted_since_the_run_began_is_not_read(
    read_logs: ReadLogs,
) -> None:
    """ChromaDB still has its text for a while. PostgreSQL is asked first."""
    world = World(answer())
    world.texts.gone_after = 0
    run = make_run(documents=[CONTRACT])

    outcome = await world.run(run)

    problem = "This document was deleted or changed, and cannot be summarized."
    assert read(outcome) == {"error": problem}
    assert (outcome.ok, outcome.sources) == (False, ())
    assert world.vectors.reads == 0  # not even read
    assert world.openai.requests == []
    assert run.budget.model_calls == 0
    assert world.texts.asked == [(USER_ID, CONTRACT.id, CONTRACT.index_id)]
    assert any(line["event"] == "summary_refused" for line in read_logs())


async def test_summary_of_a_document_that_is_deleted_meanwhile_is_not_shown() -> None:
    """The model was already writing. Its summary is paid, but nobody gets to read it."""
    world = World(answer())
    world.texts.gone_after = 1
    run = make_run(documents=[CONTRACT])

    outcome = await world.run(run)

    assert read(outcome) == {
        "error": "This document was deleted or changed, and cannot be summarized."
    }
    assert ANSWER not in outcome.content
    assert len(world.openai.requests) == 1
    assert run.sources.all() == ()  # and it is no source of the answer
    assert len(world.texts.asked) == 2


async def test_saved_summary_of_a_deleted_document_is_not_given_again() -> None:
    world = World(answer())
    await world.run(make_run(documents=[CONTRACT]))
    world.texts.gone_after = len(world.texts.asked)
    later = make_run(documents=[CONTRACT])

    outcome = await world.run(later)

    assert outcome.ok is False
    assert ANSWER not in outcome.content
    assert len(world.openai.requests) == 1  # only the first one


async def test_long_document_is_read_from_its_beginning_and_everybody_is_told() -> None:
    world = World(answer())
    long = document(2, "handbook.pdf")
    part = "word " * 400  # 2,000 bytes
    world.add(long, *[f"{number} {part}" for number in range(30)])
    run = make_run(documents=[CONTRACT, long])

    outcome = await world.run(run, "D2")

    sent = json.loads(world.openai.requests[0]["messages"][1]["content"])
    assert [text.split()[0] for text in sent["parts"]] == ["0", "1", "2", "3", "4"]  # whole parts
    assert sent["parts_in_document"] == 30
    assert size_of(json.dumps(sent["parts"])) <= SUMMARY_INPUT_BYTES
    result = read(outcome)
    assert (result["parts_read"], result["parts_in_document"]) == (5, 30)
    assert "Only the first 5 of 30 parts" in result["note"]
    assert outcome.note == "Summarized the beginning of handbook.pdf: 5 of 30 parts were read."
    assert run.not_read == 25


@pytest.mark.parametrize("alias", ["D2", "D999"])
async def test_unknown_document_is_refused_and_does_not_count(alias: str) -> None:
    world = World()
    run = make_run(documents=[CONTRACT])

    outcome = await world.run(run, alias)

    assert "no such document" in read(outcome)["error"]
    assert run.tool_runs == {}


@pytest.mark.parametrize("name", ["D0", "d1", "D1000", "contract.pdf", str(CONTRACT.id), "D1 "])
async def test_document_can_only_be_named_by_an_alias(name: str) -> None:
    world = World(answer())

    outcome = await world.run(make_run(documents=[CONTRACT]), name)

    assert outcome.ok is (name == "D1 ")  # spaces at the ends are removed
    assert len(world.openai.requests) == (1 if outcome.ok else 0)


async def test_nothing_is_paid_without_room_for_the_summary() -> None:
    world = World()
    run = make_run(documents=[CONTRACT])

    outcome = await world.run(run, room=SUMMARY_ROOM_BYTES - 1)

    assert "no room left for a summary" in read(outcome)["error"]
    assert world.openai.requests == []
    assert run.budget.model_calls == 0


@pytest.mark.parametrize(
    ("spent", "calls_made"),
    [("0.0049", 0), ("0", 4)],  # the money, or the model calls, are needed for the answer
)
async def test_summary_is_not_started_if_the_answer_could_not_be_paid_then(
    spent: str, calls_made: int
) -> None:
    world = World()
    run = make_run(documents=[CONTRACT], spent=Spent(spent))
    run.budget.model_calls = calls_made

    outcome = await world.run(run)

    assert "no budget left" in read(outcome)["error"]
    assert world.openai.requests == []
    assert world.guard.steps == []
    assert run.budget.model_calls == calls_made


async def test_summary_gives_up_after_two_attempts() -> None:
    world = World(error(500), error(500), answer())
    run = make_run(documents=[CONTRACT])

    outcome = await world.run(run)

    assert read(outcome) == {"error": "The tool failed. Do not try it again."}
    assert len(world.openai.requests) == 2
    assert run.budget.model_calls == 1  # the call was made, so it counts
    assert world.texts.saved == {}


async def test_summary_that_was_cut_off_says_so() -> None:
    cut = {"index": 0, "finish_reason": "length", "message": {"role": "assistant", "content": "A"}}
    world = World(answer(choices=[cut]))

    outcome = await world.run(make_run(documents=[CONTRACT]))

    assert read(outcome)["summary"] == "A\n[The summary was cut off here.]"


async def test_empty_summary_is_a_failure_and_is_not_kept() -> None:
    empty = {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": " "}}
    world = World(answer(choices=[empty]))

    outcome = await world.run(make_run(documents=[CONTRACT]))

    assert read(outcome) == {"error": "The model wrote no summary."}
    assert world.texts.saved == {}


async def test_summary_that_cannot_be_kept_is_still_used(read_logs: ReadLogs) -> None:
    world = World(answer())
    world.texts.broken = True

    outcome = await world.run(make_run(documents=[CONTRACT]))

    assert read(outcome)["summary"] == ANSWER
    assert any(line["event"] == "summary_not_saved" for line in read_logs())


async def test_document_that_cannot_be_read_is_a_failure() -> None:
    world = World()
    world.vectors.broken = True

    outcome = await world.run(make_run(documents=[CONTRACT]))

    assert read(outcome) == {"error": "The document cannot be read right now."}


async def test_at_most_two_summaries_per_run() -> None:
    world = World(answer(), answer())
    documents = [CONTRACT, document(2), document(3)]
    for other in documents[1:]:
        world.add(other, "Text.")
    run = make_run(documents=documents)

    outcomes = [await world.run(run, alias) for alias in ("D1", "D2", "D3")]

    assert [outcome.ok for outcome in outcomes] == [True, True, False]
    assert "2 times per question" in read(outcomes[2])["error"]
