"""Tests for buying transcriptions. OpenAI, Langfuse and the cost guard are fakes."""

import asyncio
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx2
import pytest

from app.llm.base import LLMError
from app.llm.pricing import Charge
from app.llm.tracing import LLMTracer
from app.services.cost_guard import DailyLimitError
from app.services.transcription import TranscriptionService
from tests.conftest import ReadLogs
from tests.llm_fakes import FakeSpeech, error, spoken
from tests.test_llm_service import NO_TRACING, FakeGuard, FakeLangfuse

USER_ID = uuid4()
WAV = b"RIFF private sound"
LOST = httpx2.ReadError("connection lost")
# 29.4 seconds are rounded up, and one more second is added for unknown rounding.
HIGHEST = Charge(0, 0, Decimal("0.00232500"), Decimal(31))


async def transcribe(openai: FakeSpeech, guard: FakeGuard, tracer: LLMTracer = NO_TRACING) -> str:
    service = TranscriptionService(openai.transcription(), tracer, guard)
    return await service.transcribe(WAV, 29.4, user_id=USER_ID)


@pytest.fixture
def guard() -> FakeGuard:
    return FakeGuard()


async def test_speech_is_paid_by_the_second(guard: FakeGuard, read_logs: ReadLogs) -> None:
    openai = FakeSpeech(spoken("private words", 29.4))

    assert await transcribe(openai, guard) == "private words"

    assert openai.sounds[0].startswith(WAV)
    assert guard.steps == ["reserve", "settle"]
    assert guard.reserved == HIGHEST.times(3)
    # 29.4 seconds at $0.0045 per minute
    assert guard.settled == (Charge(0, 0, Decimal("0.00220500"), Decimal("29.4")), False)
    assert "private" not in str(read_logs())


@pytest.mark.parametrize(
    ("replies", "lost", "works"),
    [
        ([error(500), spoken("x", 30)], 1, True),
        ([LOST, error(500), spoken("x", 30)], 2, True),
        ([error(429), spoken("x", 30)], 0, True),  # refused, so not billed
        ([LOST, LOST, LOST], 3, False),
    ],
)
async def test_every_attempt_that_may_be_billed_is_counted(
    guard: FakeGuard, replies: list[Any], lost: int, works: bool
) -> None:
    if works:
        await transcribe(FakeSpeech(*replies), guard)
    else:
        with pytest.raises(LLMError):
            await transcribe(FakeSpeech(*replies), guard)

    answered = Charge(0, 0, Decimal("0.00225"), Decimal(30)) if works else HIGHEST.times(0)
    assert guard.settled == (answered.plus(HIGHEST.times(lost)), lost > 0)


async def test_refused_call_is_free(guard: FakeGuard) -> None:
    with pytest.raises(LLMError):
        await transcribe(FakeSpeech(error(401)), guard)

    assert guard.steps == ["reserve", "release"]


async def test_unknown_cost_counts_as_the_highest(guard: FakeGuard) -> None:
    assert await transcribe(FakeSpeech(spoken("x", None)), guard) == "x"

    assert guard.settled == (HIGHEST, True)


async def test_more_seconds_than_reserved_are_charged_and_reported(
    guard: FakeGuard, read_logs: ReadLogs
) -> None:
    await transcribe(FakeSpeech(spoken("x", 60)), guard)

    assert guard.settled == (Charge(0, 0, Decimal("0.0045"), Decimal(60)), False)
    assert "audio_seconds_underestimated" in str(read_logs())


async def test_nothing_is_sent_without_a_budget(guard: FakeGuard) -> None:
    guard.limit_reached = True
    openai = FakeSpeech()

    with pytest.raises(DailyLimitError):
        await transcribe(openai, guard)

    assert openai.sounds == []


async def test_stopped_call_keeps_its_reservation(guard: FakeGuard) -> None:
    openai = FakeSpeech(spoken("x"))
    openai.may_answer.clear()
    task = asyncio.create_task(transcribe(openai, guard))
    await openai.arrived.acquire()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert guard.steps == ["reserve"]


@pytest.mark.parametrize("capture", [True, False])
async def test_langfuse_never_gets_the_sound(guard: FakeGuard, capture: bool) -> None:
    langfuse = FakeLangfuse()
    tracer = LLMTracer(langfuse.client, capture_content=capture)

    await transcribe(FakeSpeech(spoken("private words")), guard, tracer)

    record = str(langfuse.read_one())
    assert "gpt-transcribe" in record
    assert "RIFF" not in record
    assert ("private words" in record) == capture
