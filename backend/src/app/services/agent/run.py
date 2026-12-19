"""What one run of the agent knows: who asks, what they may use, and what was shown."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from app.models import ContentType
from app.services.agent.budget import RunBudget
from app.services.retrieval import Passage
from app.websearch.base import WebResult

MAX_SOURCES = 999  # a citation has at most three digits

SourceKind = Literal["passage", "summary", "web"]


@dataclass(frozen=True)
class DocumentRef:
    """A ready document of the user. The model only ever sees `alias` and `filename`.

    It never gets a real ID, so it cannot ask for the document of somebody else.
    """

    alias: str  # "D1", "D2"...
    id: UUID
    filename: str
    type: ContentType
    file_hash: str  # SHA-256 of the file
    index_id: UUID  # the valid vectors in ChromaDB


@dataclass(frozen=True)
class Source:
    """Something that was shown to the model, and that the answer may cite by its number."""

    number: int
    kind: SourceKind
    document_id: UUID | None = None  # not for the web
    chunk_id: UUID | None = None  # passages only
    filename: str | None = None
    type: ContentType | None = None
    page: int | None = None
    start_seconds: float | None = None
    end_seconds: float | None = None
    url: str | None = None  # the web only
    title: str | None = None


class Sources:
    """All sources of a run, numbered from 1 in the order in which they were shown.

    A tool adds a source only when the model really gets its text. So a number that is not
    in here is a number that the model has invented.
    """

    def __init__(self) -> None:
        self._sources: list[Source] = []
        self._numbers: dict[tuple[SourceKind, str], int] = {}

    def __len__(self) -> int:
        return len(self._sources)

    def all(self) -> tuple[Source, ...]:
        return tuple(self._sources)

    def _add(self, kind: SourceKind, key: str, make: Callable[[int], Source]) -> int:
        """The same thing keeps its number if it is found again."""
        if (number := self._numbers.get((kind, key))) is not None:
            return number
        if len(self._sources) >= MAX_SOURCES:
            raise ValueError("Too many sources in one run")
        number = len(self._sources) + 1
        self._sources.append(make(number))
        self._numbers[kind, key] = number
        return number

    def add_passage(self, passage: Passage) -> int:
        return self._add(
            "passage",
            str(passage.chunk_id),
            lambda number: Source(
                number,
                "passage",
                document_id=passage.document_id,
                chunk_id=passage.chunk_id,
                filename=passage.filename,
                type=passage.type,
                page=passage.page,
                start_seconds=passage.start_seconds,
                end_seconds=passage.end_seconds,
            ),
        )

    def add_summary(self, document: DocumentRef) -> int:
        return self._add(
            "summary",
            str(document.id),
            lambda number: Source(
                number,
                "summary",
                document_id=document.id,
                filename=document.filename,
                type=document.type,
            ),
        )

    def add_web(self, result: WebResult) -> int:
        return self._add(
            "web",
            result.url,
            lambda number: Source(number, "web", url=result.url, title=result.title),
        )


@dataclass
class AgentRun:
    user_id: UUID  # from the login token, never from the model
    question: str  # as the user typed it
    documents: Mapping[str, DocumentRef]  # by alias
    web_search_allowed: bool  # the user has allowed it for this question
    budget: RunBudget
    sources: Sources = field(default_factory=Sources)
    tool_runs: dict[str, int] = field(default_factory=dict)  # how often each tool has run
    # What a report must admit. Passages, web results and parts of a document that were
    # found but not read, because there was no room for them.
    not_read: int = 0
    failed_steps: int = 0  # calls of a tool that did not work
    calls_made: set[tuple[str, str]] = field(default_factory=set)  # tool and arguments
