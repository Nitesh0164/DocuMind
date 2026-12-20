"""Fakes for the tests of the agent. Nothing here talks to a server."""

from collections.abc import Sequence
from decimal import Decimal
from uuid import UUID, uuid4

from app.models import ContentType
from app.services.agent.budget import RunBudget
from app.services.agent.run import AgentRun, DocumentRef
from app.services.media_texts import MediaTexts, TextKey
from app.services.retrieval import Passage, RetrievalService
from app.services.web_search import WebSearchService
from app.vectorstore.chroma import ChromaStore, ChunkText, VectorStoreError
from app.websearch.base import WebResult

USER_ID = uuid4()
MAX_COST = Decimal("0.01")
KEPT_FOR_ANSWER = Decimal("0.005")
PLENTY_OF_ROOM = 16_000


class Spent:
    """What the usage rows of the run add up to. A test sets the value."""

    def __init__(self, value: str = "0") -> None:
        self.value = Decimal(value)
        self.problem: Exception | None = None

    async def __call__(self) -> Decimal:
        if self.problem:
            raise self.problem
        return self.value


def document(number: int = 1, filename: str = "contract.pdf") -> DocumentRef:
    return DocumentRef(f"D{number}", uuid4(), filename, ContentType.PDF, "a" * 64, uuid4())


def make_run(
    question: str = "How long is the notice period?",
    documents: Sequence[DocumentRef] = (),
    *,
    web: bool = False,
    spent: Spent | None = None,
    user_id: UUID = USER_ID,
) -> AgentRun:
    budget = RunBudget(spent or Spent(), max_cost=MAX_COST, kept_for_answer=KEPT_FOR_ANSWER)
    by_alias = {document.alias: document for document in documents}
    return AgentRun(user_id, question, by_alias, web_search_allowed=web, budget=budget)


def passage(text: str, page: int | None = 1, of: DocumentRef | None = None) -> Passage:
    return Passage(
        chunk_id=uuid4(),
        document_id=of.id if of else uuid4(),
        filename=of.filename if of else "other.pdf",
        page=page,
        text=text,
    )


class FakeRetrieval(RetrievalService):
    def __init__(self, *passages: Passage) -> None:
        self.passages = list(passages)
        self.searches: list[tuple[UUID, str]] = []
        self.problem: Exception | None = None

    def highest_cost(self, question: str) -> Decimal:
        return Decimal("0.000006")

    async def search(
        self, owner_id: UUID, question: str, *, indexes: Sequence[UUID] | None = None
    ) -> list[Passage]:
        self.searches.append((owner_id, question))
        if self.problem:
            raise self.problem
        return self.passages


class FakeVectors(ChromaStore):
    """Holds the chunks of documents, by owner, document and index."""

    def __init__(self) -> None:
        self.chunks: dict[tuple[UUID, UUID, UUID], list[ChunkText]] = {}
        self.broken = False
        self.reads = 0

    def add(self, owner_id: UUID, document: DocumentRef, *texts: str) -> None:
        self.chunks[owner_id, document.id, document.index_id] = [
            ChunkText(position, position + 1, text) for position, text in enumerate(texts)
        ]

    async def load_texts(
        self, owner_id: UUID, document_id: UUID, index_id: UUID, limit: int
    ) -> tuple[list[ChunkText], int]:
        self.reads += 1
        if self.broken:
            raise VectorStoreError
        chunks = self.chunks.get((owner_id, document_id, index_id), [])
        return chunks[:limit], len(chunks)


class FakeTexts(MediaTexts):
    """Like the table media_texts: a text belongs to a document, and that to one owner."""

    def __init__(self) -> None:
        self.owners: dict[UUID, UUID] = {}  # by document
        self.saved: dict[tuple[UUID, TextKey], str] = {}
        self.broken = False
        self.gone_after: int | None = (
            None  # the document is deleted after this many questions about it
        )
        self.asked: list[tuple[UUID, UUID, UUID]] = []

    async def document_is_ready(self, owner_id: UUID, document_id: UUID, index_id: UUID) -> bool:
        self.asked.append((owner_id, document_id, index_id))
        return self.gone_after is None or len(self.asked) <= self.gone_after

    async def find(self, owner_id: UUID, document_id: UUID, key: TextKey) -> str | None:
        if self.owners.get(document_id) != owner_id:
            return None
        return self.saved.get((document_id, key))

    async def save(self, document_id: UUID, key: TextKey, content: str) -> None:
        if self.broken:
            raise RuntimeError("the document is gone")
        self.saved[document_id, key] = content


class FakeWebSearches(WebSearchService):
    def __init__(self, *results: WebResult) -> None:
        self.results = list(results)
        self.queries: list[tuple[UUID, str]] = []
        self.problem: Exception | None = None

    async def search(self, user_id: UUID, query: str) -> list[WebResult]:
        self.queries.append((user_id, query))
        if self.problem:
            raise self.problem
        return self.results
