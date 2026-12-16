"""Turns texts into vectors with OpenAI's embedding model."""

from collections.abc import Sequence

from openai import AsyncOpenAI
from openai.types import CreateEmbeddingResponse
from tenacity.wait import wait_base

from app.core.config import OpenAIEmbeddingModel
from app.core.logging import get_logger
from app.llm.base import EmbeddingResult, LLMError, Price, TokenUsage
from app.llm.openai_provider import (
    ATTEMPT_TIMEOUT_SECONDS,
    DEFAULT_WAIT,
    MAX_ATTEMPTS,
    ask_with_retries,
)
from app.llm.pricing import EMBEDDING_PRICES

# Vectors of different models cannot be compared, so changing the model means that every
# document must be processed again.
EMBEDDING_MODEL: OpenAIEmbeddingModel = "text-embedding-3-small"
DIMENSIONS = 1536  # numbers per vector

logger = get_logger(__name__)


class OpenAIEmbeddings:
    """Implements EmbeddingProvider with OpenAI's Embeddings API."""

    name = "openai"
    model = EMBEDDING_MODEL
    max_attempts = MAX_ATTEMPTS

    def __init__(
        self,
        client: AsyncOpenAI,
        *,
        attempt_timeout: float = ATTEMPT_TIMEOUT_SECONDS,
        wait: wait_base = DEFAULT_WAIT,
    ) -> None:
        self._client = client
        self._attempt_timeout = attempt_timeout
        self._wait = wait

    @property
    def price(self) -> Price:
        return EMBEDDING_PRICES[self.model]

    async def embed(self, texts: Sequence[Sequence[int]]) -> EmbeddingResult:
        response, uncertain_attempts = await ask_with_retries(
            lambda: self._ask_once(texts),
            model=self.model,
            attempt_timeout=self._attempt_timeout,
            wait=self._wait,
        )
        vectors = [item.embedding for item in sorted(response.data, key=lambda i: i.index)]
        positions = sorted(item.index for item in response.data)
        if positions != list(range(len(texts))) or any(len(v) != DIMENSIONS for v in vectors):
            logger.error("embeddings_incomplete", expected=len(texts), received=len(vectors))
            raise LLMError(
                "The AI model could not answer. Please try again later.",
                uncertain_attempts=uncertain_attempts + 1,  # this one was certainly processed
            )
        return EmbeddingResult(
            vectors, TokenUsage(response.usage.prompt_tokens, 0), uncertain_attempts
        )

    async def _ask_once(self, texts: Sequence[Sequence[int]]) -> CreateEmbeddingResponse:
        # Token numbers instead of text: so we know before the call exactly what it costs.
        return await self._client.embeddings.create(
            model=self.model, input=[list(tokens) for tokens in texts]
        )
