"""Asks the fine-tuned model on this computer. It never asks OpenAI.

The model runs in llama-server, which speaks OpenAI's Chat Completions API. So the OpenAI SDK is
used again, with the address of that server. If the server is down or busy, the call fails with
an error. Nothing here falls back to a paid model.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Sequence
from contextlib import aclosing, asynccontextmanager
from decimal import Decimal

from openai import AsyncOpenAI, AsyncStream
from openai.types.chat import ChatCompletion, ChatCompletionChunk
from tenacity import wait_none

from app.core.config import Settings
from app.core.logging import get_logger
from app.llm.base import (
    ChatMessage,
    ImageInput,
    LLMError,
    LLMResult,
    LLMUnavailableError,
    Price,
    StreamFinished,
    StreamStarted,
    ToolSpec,
)
from app.llm.openai_provider import ChatCompletionsProvider, _to_openai

# The model was trained and tested with answers up to this length.
MAX_OUTPUT_TOKENS = 256
# How long a call waits for a free place before it gives up.
QUEUE_SECONDS = 30.0
FREE = Price(input=Decimal(0), cached_input=Decimal(0), cache_write=Decimal(0), output=Decimal(0))

logger = get_logger(__name__)


def create_local_client(settings: Settings) -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url=f"{str(settings.local_model_url).rstrip('/')}/v1",
        api_key="not-needed",  # llama-server asks for none. The key of OpenAI is never sent
        max_retries=0,
    )


class LocalProvider(ChatCompletionsProvider):
    """Implements LLMProvider with llama-server."""

    name = "local"

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        *,
        timeout: float,
        max_concurrent: int,
        queue_timeout: float = QUEUE_SECONDS,
    ) -> None:
        # One attempt: a second one doubles the waiting time, and asking again costs nothing.
        super().__init__(
            client,
            model,
            attempt_timeout=timeout,  # until the first text: the model reads the passages
            stream_timeout=timeout,  # from the first text to the end
            wait=wait_none(),
            attempts=1,
        )
        # The server answers one request after the other. More would only wait inside it,
        # until their time is over.
        self._places = asyncio.Semaphore(max_concurrent)
        self._queue_timeout = queue_timeout

    @property
    def price(self) -> Price:
        return FREE

    def highest_image_tokens(self, image: ImageInput) -> int:
        raise LLMError("The local model cannot read images.", uncertain_attempts=0)

    def expected_image_tokens(self, image: ImageInput) -> int:
        raise LLMError("The local model cannot read images.", uncertain_attempts=0)

    @asynccontextmanager
    async def _place(self) -> AsyncIterator[None]:
        """Wait for a free place. If none gets free in time, say that the model is busy."""
        try:
            async with asyncio.timeout(self._queue_timeout):
                await self._places.acquire()
        except TimeoutError:
            logger.warning("local_model_busy", model=self._model)
            raise LLMUnavailableError(
                "The local model is busy. Please try again in a moment.", uncertain_attempts=0
            ) from None
        try:
            yield
        finally:
            self._places.release()

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        *,
        max_output_tokens: int,
        tools: Sequence[ToolSpec] = (),
        max_attempts: int | None = None,
    ) -> LLMResult:
        if tools:
            # It was never trained or tested with tools. Refused before anything is sent.
            raise LLMError("The local model cannot use tools.", uncertain_attempts=0)
        async with self._place():
            return await super().complete(
                messages, max_output_tokens=max_output_tokens, max_attempts=max_attempts
            )

    async def stream(
        self, messages: Sequence[ChatMessage], *, max_output_tokens: int
    ) -> AsyncGenerator[StreamStarted | str | StreamFinished]:
        # The place is kept until the stream is closed, also if the user leaves early.
        async with self._place():
            events = super().stream(messages, max_output_tokens=max_output_tokens)
            async with aclosing(events):
                async for event in events:
                    yield event

    async def _ask_once(
        self, messages: Sequence[ChatMessage], max_output_tokens: int, tools: Sequence[ToolSpec]
    ) -> ChatCompletion:
        # `tools` is always empty here: complete() refuses them.
        return await self._client.chat.completions.create(
            model=self._model,
            messages=[_to_openai(message) for message in messages],
            max_tokens=min(max_output_tokens, MAX_OUTPUT_TOKENS),
            temperature=0,  # always the most likely word, as in the tests of the model
        )

    async def _start_stream(
        self, messages: Sequence[ChatMessage], max_output_tokens: int
    ) -> AsyncStream[ChatCompletionChunk]:
        return await self._client.chat.completions.create(
            model=self._model,
            messages=[_to_openai(message) for message in messages],
            max_tokens=min(max_output_tokens, MAX_OUTPUT_TOKENS),
            temperature=0,
            stream=True,
            stream_options={"include_usage": True},  # for the token counts in the usage row
        )
