"""The tools that read the user's own documents.

Both get the user from the run, which got it from the login token. The model can name a
document only by an alias such as "D1", and the run knows only the documents of this user.
"""

import hashlib
from typing import Annotated

from pydantic import Field

from app.core.logging import get_logger
from app.llm.base import ChatMessage
from app.llm.prompts import SUMMARIZE_DOCUMENT, get_prompt
from app.services.agent.limits import MAX_ATTEMPTS
from app.services.agent.run import MAX_SOURCES, AgentRun, DocumentRef
from app.services.agent.tools import (
    Arguments,
    Entry,
    Tool,
    ToolFailedError,
    ToolOutcome,
    ToolRefusedError,
    number_that_fit,
    size_of,
    to_json,
)
from app.services.image_description import remove_unusable
from app.services.llm import LLMService
from app.services.media_texts import MediaTexts, TextKey
from app.services.retrieval import Passage, RetrievalService
from app.vectorstore.chroma import ChromaStore, ChunkText, VectorStoreError

logger = get_logger(__name__)

SUMMARY_OPERATION = "agent_summary"  # the name in cost reports
# The text of a document that one summary may read. It must leave room for the prompt
# inside the limit of a model call, and money for the answer inside the limit of a run.
SUMMARY_INPUT_BYTES = 12_000
SUMMARY_OUTPUT_TOKENS = 400
# A summary of 400 tokens is rarely longer than this. Checked before we pay for one.
SUMMARY_ROOM_BYTES = 2_500
_FIRST_CHUNKS = 40  # more than can fit into SUMMARY_INPUT_BYTES
_CUT_OFF = "[The summary was cut off here.]"


def _alias_of(run: AgentRun, document_id: object) -> str | None:
    for alias, document in run.documents.items():
        if document.id == document_id:
            return alias
    return None


class SearchArguments(Arguments):
    query: Annotated[
        str,
        Field(min_length=1, max_length=300, description="What to look for, in a few words."),
    ]


class SearchDocuments(Tool[SearchArguments]):
    name = "search_documents"
    description = (
        "Find the passages in the user's own documents that fit a query best. Returns up to"
        " 5 passages, each with the number of its source. Use it for every question about"
        " the content of the documents."
    )
    arguments = SearchArguments
    max_per_run = 3

    def __init__(self, retrieval: RetrievalService) -> None:
        self._retrieval = retrieval

    async def run(self, arguments: SearchArguments, run: AgentRun, room: int) -> ToolOutcome:
        # The query is turned into a vector, and that costs a little.
        await run.budget.check_cost(self._retrieval.highest_cost(arguments.query))
        passages = await self._retrieval.search(run.user_id, arguments.query)
        if not passages:
            note = "Nothing in the documents fits this query."
            return ToolOutcome(to_json({"passages": [], "note": note}), ok=True, note=note)

        def make_entry(passage: Passage, number: int) -> Entry:
            entry: Entry = {
                "source": number,
                "document": _alias_of(run, passage.document_id) or passage.filename,
            }
            if passage.page is not None:
                entry["page"] = passage.page
            if passage.start_seconds is not None:
                entry["second"] = round(passage.start_seconds)
            return entry | {"text": passage.text}

        def wrap(entries: list[Entry], left_out: int) -> Entry:
            result: Entry = {"passages": entries}
            if left_out:
                result["left_out"] = left_out
                result["note"] = (
                    f"{left_out} more passages were found, but there was no room for them."
                    " If your answer may be incomplete because of that, say so."
                )
            return result

        shown = passages[: number_that_fit(passages, room, make_entry, wrap)]
        left_out = len(passages) - len(shown)
        run.not_read += left_out  # a report says so
        if not shown:
            raise ToolFailedError(
                f"{left_out} passages were found, but there is no room left to read them."
                " Answer with what you have, and say that not everything could be read.",
                note=f"{left_out} passages were found, but there was no room left to read them.",
            )
        numbers = [run.sources.add_passage(passage) for passage in shown]
        entries = [
            make_entry(passage, number) for passage, number in zip(shown, numbers, strict=True)
        ]
        note = f"Found {len(shown)} passages in your documents."
        if left_out:
            note += f" {left_out} more did not fit and were not read."
        return ToolOutcome(to_json(wrap(entries, left_out)), True, note, tuple(numbers))


class SummarizeArguments(Arguments):
    document: Annotated[
        str,
        Field(
            pattern=r"^D[1-9][0-9]{0,2}$",
            description='The name of a document from the list, such as "D1".',
        ),
    ]


class SummarizeDocument(Tool[SummarizeArguments]):
    """Lets the model write a summary of one document, and keeps it for the next time.

    The summary is kept per document, and a document belongs to one user. The key also
    holds the checksum of the file and of the text that was read, the model and the version
    of the prompt. If any of them changes, a new summary is written.
    """

    name = "summarize_document"
    description = (
        "Get a summary of one of the user's documents, at most 200 words. Use it when the"
        " user asks what a document is about. For a certain fact, search_documents is"
        " better. A long document is read only from its beginning: the result says so."
    )
    arguments = SummarizeArguments
    max_per_run = 2

    def __init__(self, vectors: ChromaStore, texts: MediaTexts, llm: LLMService) -> None:
        self._vectors = vectors
        self._texts = texts
        self._llm = llm

    async def run(self, arguments: SummarizeArguments, run: AgentRun, room: int) -> ToolOutcome:
        document = run.documents.get(arguments.document)
        if document is None:
            raise ToolRefusedError(
                "There is no such document. Use a name from the list.",
                note="A document was asked for that is not in your list. Nothing was done.",
            )
        if room < SUMMARY_ROOM_BYTES:
            raise ToolRefusedError(
                "There is no room left for a summary. Answer with what you have.",
                note="There was no room left for a summary.",
            )
        # The list of documents is as old as the run. ChromaDB still has the text of a
        # document that was deleted since, so PostgreSQL is asked: before the text is
        # read, and again before the summary is shown.
        await self._check_still_there(run, document)
        parts, total = await self._read(run, document)
        text = await self._summarize(run, document, parts, total)
        await self._check_still_there(run, document)

        result: Entry = {"source": MAX_SOURCES, "document": document.alias, "summary": text}
        note = f"Summarized {document.filename}."
        if len(parts) < total:
            result["parts_read"] = len(parts)
            result["parts_in_document"] = total
            result["note"] = (
                f"Only the first {len(parts)} of {total} parts of this document were read."
                " The summary does not cover the rest. Say that to the user."
            )
            note = (
                f"Summarized the beginning of {document.filename}:"
                f" {len(parts)} of {total} parts were read."
            )
        if size_of(to_json(result)) > room:
            # It is paid and kept, but it is not shown as a source that nobody could read.
            raise ToolFailedError(
                "The summary is too long for the room that is left. Answer with what you have.",
                note="The summary was too long for the room that was left, and was not read.",
            )
        number = run.sources.add_summary(document)
        run.not_read += total - len(parts)
        return ToolOutcome(to_json(result | {"source": number}), True, note, (number,))

    async def _check_still_there(self, run: AgentRun, document: DocumentRef) -> None:
        if not await self._texts.document_is_ready(run.user_id, document.id, document.index_id):
            logger.info("summary_refused", reason="document_changed")
            problem = "This document was deleted or changed, and cannot be summarized."
            raise ToolFailedError(problem, note=problem)

    async def _read(self, run: AgentRun, document: DocumentRef) -> tuple[list[ChunkText], int]:
        """The parts from the start of the document that fit, as wholes, and the number of
        all parts."""
        try:
            chunks, total = await self._vectors.load_texts(
                run.user_id, document.id, document.index_id, _FIRST_CHUNKS
            )
        except VectorStoreError:
            problem = "The document cannot be read right now."
            raise ToolFailedError(problem, note=problem) from None
        parts: list[ChunkText] = []
        size = 0
        for chunk in chunks:
            size += size_of(to_json({"text": chunk.text}))
            if size > SUMMARY_INPUT_BYTES:
                break
            parts.append(chunk)
        if not parts:
            # Deleted or indexed again since the run began, or one part is far too large.
            problem = "This document cannot be summarized."
            raise ToolFailedError(problem, note=problem)
        return parts, total

    async def _summarize(
        self, run: AgentRun, document: DocumentRef, parts: list[ChunkText], total: int
    ) -> str:
        prompt = get_prompt(SUMMARIZE_DOCUMENT)
        content = to_json(
            {
                "filename": document.filename,
                "parts": [chunk.text for chunk in parts],
                "parts_in_document": total,
            }
        )
        checksum = hashlib.sha256(f"{document.file_hash}\n{content}".encode()).hexdigest()
        key = TextKey(checksum, self._llm.model, prompt.label)
        saved = await self._texts.find(run.user_id, document.id, key)
        if saved is not None:
            logger.info("summary_reused")
            return saved

        messages = [ChatMessage("system", prompt.render()), ChatMessage("user", content)]
        # A call of the chat model like those of the loop: it counts in the same limits.
        estimate = self._llm.estimate(messages, SUMMARY_OUTPUT_TOKENS, max_attempts=MAX_ATTEMPTS)
        await run.budget.take_model_call(estimate.reserved)
        result = await self._llm.complete(
            messages,
            operation=SUMMARY_OPERATION,
            user_id=run.user_id,
            prompt=prompt,
            max_output_tokens=SUMMARY_OUTPUT_TOKENS,
            max_attempts=MAX_ATTEMPTS,
        )
        text = remove_unusable(result.text)
        if not text:
            problem = "The model wrote no summary."
            raise ToolFailedError(problem, note=problem)
        if result.finish_reason == "length":
            logger.warning("summary_cut_off")
            text = f"{text}\n{_CUT_OFF}"
        try:
            await self._texts.save(document.id, key, text)
        except Exception:
            # For example: the document was deleted meanwhile. The text is paid, so use it.
            logger.exception("summary_not_saved")
        return text
