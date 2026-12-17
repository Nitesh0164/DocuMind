"""Turns speech into text with OpenAI's transcription model."""

from decimal import Decimal

from openai import AsyncOpenAI
from openai.types.audio import Transcription
from openai.types.audio.transcription import UsageDuration
from tenacity.wait import wait_base

from app.core.config import OpenAITranscriptionModel
from app.llm.base import TranscriptionResult
from app.llm.openai_provider import (
    ATTEMPT_TIMEOUT_SECONDS,
    DEFAULT_WAIT,
    MAX_ATTEMPTS,
    ask_with_retries,
)
from app.llm.pricing import TRANSCRIPTION_PRICES

TRANSCRIPTION_MODEL: OpenAITranscriptionModel = "gpt-transcribe"


class OpenAITranscription:
    """Implements TranscriptionProvider with OpenAI's Audio API."""

    name = "openai"
    model = TRANSCRIPTION_MODEL
    price_per_minute = TRANSCRIPTION_PRICES[TRANSCRIPTION_MODEL]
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

    async def transcribe(self, wav: bytes) -> TranscriptionResult:
        answer, uncertain_attempts = await ask_with_retries(
            lambda: self._ask_once(wav),
            model=self.model,
            attempt_timeout=self._attempt_timeout,
            wait=self._wait,
        )
        seconds = (
            Decimal(str(answer.usage.seconds)) if isinstance(answer.usage, UsageDuration) else None
        )
        return TranscriptionResult(answer.text, seconds, uncertain_attempts)

    async def _ask_once(self, wav: bytes) -> Transcription:
        # The name of the user's file stays with us. OpenAI only needs the extension.
        return await self._client.audio.transcriptions.create(
            model=self.model, file=("sound.wav", wav, "audio/wav"), response_format="json"
        )
