"""The one way to buy transcriptions. Adds the cost guard, tracing and logs to every call."""

import time
from decimal import ROUND_CEILING, Decimal
from uuid import UUID

from app.core.logging import get_logger
from app.llm.base import TranscriptionProvider
from app.llm.pricing import CallCost, Charge, charge_for_audio
from app.llm.tracing import LLMTracer
from app.services.cost_guard import CostGuard
from app.services.llm import milliseconds_since

logger = get_logger(__name__)

OPERATION = "transcription"  # the name in cost reports


class TranscriptionService:
    def __init__(
        self, provider: TranscriptionProvider, tracer: LLMTracer, guard: CostGuard
    ) -> None:
        self._provider = provider
        self._tracer = tracer
        self._guard = guard

    @property
    def model(self) -> str:
        return self._provider.model

    def _charge(self, seconds: Decimal) -> Charge:
        return charge_for_audio(self._provider.price_per_minute, seconds)

    def _highest_charge(self, seconds: float) -> Charge:
        """For one attempt. OpenAI does not say how it rounds, so we add more than a second."""
        return self._charge(Decimal(seconds).to_integral_value(ROUND_CEILING) + 1)

    def estimate(self, seconds: float) -> CallCost:
        return CallCost(
            expected=self._charge(Decimal(str(seconds))).cost,
            reserved=self._highest_charge(seconds).times(self._provider.max_attempts).cost,
        )

    async def transcribe(self, wav: bytes, seconds: float, *, user_id: UUID) -> str:
        """Return what is said, or nothing. Raises DailyLimitError or LLMError."""
        highest = self._highest_charge(seconds)  # per attempt
        reservation = await self._guard.reserve(
            self._provider,
            highest.times(self._provider.max_attempts),
            operation=OPERATION,
            user_id=user_id,
        )
        trace = self._tracer.start_transcription(
            self._provider, seconds=seconds, operation=OPERATION, user_id=user_id
        )
        started_at = time.perf_counter()
        try:
            result = await self._provider.transcribe(wav)
        except BaseException as error:  # also when the job is cancelled
            trace.fail(type(error).__name__)
            await self._guard.settle_failed(
                reservation, error, highest, milliseconds_since(started_at)
            )
            raise
        latency_ms = milliseconds_since(started_at)
        # If OpenAI does not say what it charges, count the highest cost.
        billed = highest if result.seconds is None else self._charge(result.seconds)
        trace.finish_transcription(result, billed.cost)
        if billed.audio_seconds > highest.audio_seconds:
            logger.error(
                "audio_seconds_underestimated",
                expected=str(highest.audio_seconds),
                billed=str(billed.audio_seconds),
            )
        logger.info(
            "speech_transcribed",
            model=self._provider.model,
            audio_seconds=str(billed.audio_seconds),
            cost_usd=f"{billed.cost:f}",
            uncertain_attempts=result.uncertain_attempts,
            latency_ms=latency_ms,
        )
        await self._guard.settle(
            reservation,
            billed.plus(highest.times(result.uncertain_attempts)),
            latency_ms,
            is_estimate=result.uncertain_attempts > 0 or result.seconds is None,
        )
        return result.text
