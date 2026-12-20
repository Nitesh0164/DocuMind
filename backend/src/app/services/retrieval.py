"""Finds the passages of a user's documents that fit a question best.

ChromaDB finds similar vectors, but PostgreSQL decides what counts. ChromaDB can still hold
vectors of unfinished attempts, so it is only asked about the valid index of each ready
document, and every ID it returns is looked up in PostgreSQL again.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from http import HTTPStatus
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.core.threads import run_in_thread
from app.llm.tokenizer import load_tokenizer
from app.models import ContentType
from app.repositories.chunk import ChunkRepository
from app.repositories.document import DocumentRepository
from app.services.embeddings import EmbeddingService
from app.vectorstore.chroma import ChromaStore, VectorStoreError

logger = get_logger(__name__)

TOP_K = 5
# Asked for in addition, in case PostgreSQL does not confirm some of them.
_SPARE = 5
OPERATION = "question_embedding"  # the name in cost reports


class SearchUnavailableError(AppError):
    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "search_unavailable"

    def __init__(self) -> None:
        super().__init__("Your documents cannot be searched right now. Please try again later.")


@dataclass(frozen=True)
class Passage:
    """A chunk that PostgreSQL has confirmed. The file name and place come from there too."""

    chunk_id: UUID
    document_id: UUID
    filename: str
    page: int | None
    text: str = field(repr=False)
    type: ContentType = ContentType.PDF
    start_seconds: float | None = None  # videos only
    end_seconds: float | None = None


class RetrievalService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: EmbeddingService,
        vectors: ChromaStore,
        top_k: int = TOP_K,
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings
        self._vectors = vectors
        self._top_k = top_k  # only the evals use another value

    def highest_cost(self, question: str) -> Decimal:
        """The most that search() can reserve for this question.

        A token is at least one byte, so a text never has more tokens than bytes.
        """
        return self._embeddings.highest_cost(len(question.encode()))

    def describe(self) -> dict[str, str | int]:
        """What decides which passages a question finds, apart from the documents."""
        return {"embedding_model": self._embeddings.model, "top_k": self._top_k, "spare": _SPARE}

    async def ready_indexes(self, owner_id: UUID) -> list[UUID]:
        """The valid index of each ready document of this owner: exactly what search() reads.

        A document gets a new index whenever it is processed. So this list changes if a
        document is added, removed or indexed again, and stays the same otherwise.
        """
        async with self._session_factory() as session:
            return await DocumentRepository(session).list_ready_indexes(owner_id)

    async def search(
        self, owner_id: UUID, question: str, *, indexes: Sequence[UUID] | None = None
    ) -> list[Passage]:
        """Return up to top_k passages, the best one first.

        `indexes`: search only these, as ready_indexes() has returned them a moment ago. The
        answer cache names them in its key, so the answer must be made from exactly them.
        PostgreSQL still confirms every passage, so an index that is gone finds nothing.
        Raises DailyLimitError, LLMError or SearchUnavailableError.
        """
        index_ids = list(indexes) if indexes is not None else await self.ready_indexes(owner_id)
        if not index_ids:
            return []  # nothing to search, so do not pay for an embedding

        tokenize = await run_in_thread(load_tokenizer)
        [vector] = await self._embeddings.embed(
            [tokenize(question)], user_id=owner_id, operation=OPERATION
        )
        try:
            found = await self._vectors.search(owner_id, index_ids, vector, self._top_k + _SPARE)
        except VectorStoreError:
            raise SearchUnavailableError from None

        async with self._session_factory() as session:
            places = await ChunkRepository(session).find_ready(
                owner_id, [chunk.id for chunk in found]
            )
        confirmed = [chunk for chunk in found if chunk.id in places]
        if len(confirmed) < len(found):
            logger.warning("vectors_not_confirmed", number=len(found) - len(confirmed))
        best = confirmed[: self._top_k]
        # Phase 4 can use the similarities to choose a lower limit.
        logger.info("passages_found", similarities=[round(chunk.similarity, 3) for chunk in best])
        return [
            Passage(
                chunk_id=chunk.id,
                document_id=places[chunk.id].document_id,
                filename=places[chunk.id].filename,
                page=places[chunk.id].page,
                text=chunk.text,
                type=places[chunk.id].type,
                start_seconds=places[chunk.id].start_seconds,
                end_seconds=places[chunk.id].end_seconds,
            )
            for chunk in best
        ]
