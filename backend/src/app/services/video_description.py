"""Turns a video into passages, one for each part of about 30 seconds.

1. Split the video. Nothing is paid for that.
2. Look which texts an earlier attempt has already bought and saved.
3. Check that the user's daily budget covers all that is missing.
4. Buy the missing texts one after the other, and save each at once: what is said in each
   part, and then what its pictures show.

One after the other, because calls at the same time would all need their reservation at the
same moment. The daily limit of a user is too small for that.

As for images, a crash between buying and saving loses that one text.
"""

import hashlib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from app.core.logging import get_logger
from app.ingestion.limits import VideoLimits
from app.ingestion.video import Picture, UnreadableVideoError, VideoPart, split_video
from app.llm.base import ChatMessage, ImageInput
from app.llm.pricing import CallCost, calculate_budget
from app.llm.prompts import DESCRIBE_VIDEO, get_prompt
from app.services.cost_guard import CostGuard
from app.services.image_description import read_description, remove_unusable
from app.services.llm import LLMService
from app.services.media_texts import MediaTexts, TextKey
from app.services.transcription import TranscriptionService

logger = get_logger(__name__)

OPERATION = "video_description"  # the name in cost reports
_MAX_OUTPUT_TOKENS = 800
# The model for speech gets no prompt. This names how we ask it and keep its answer.
_SPEECH_LABEL = "transcribe@1"
_NO_SPEECH = "Speech: none"
_NO_DESCRIPTION = "Description: none"
# Far more than anybody can say in 40 seconds. Such models sometimes repeat a word forever.
_MAX_SPEECH_LENGTH = 2000


@dataclass(frozen=True)
class VideoPassage:
    start: float  # seconds
    end: float
    text: str = field(repr=False)


@dataclass(frozen=True)
class _Purchase:
    """A text that we need, and how to buy it."""

    key: TextKey
    cost: CallCost
    ask: Callable[[], Awaitable[str]]


def format_time(seconds: float) -> str:
    """For example "1:05"."""
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}:{rest:02}"


def _hash_pictures(pictures: Sequence[Picture]) -> str:
    digest = hashlib.sha256()
    for picture in pictures:
        digest.update(f"{picture.second}:{hashlib.sha256(picture.jpeg).hexdigest()} ".encode())
    return digest.hexdigest()


class VideoDescriber:
    def __init__(
        self,
        texts: MediaTexts,
        llm: LLMService,
        transcription: TranscriptionService,
        guard: CostGuard,
        limits: VideoLimits,
    ) -> None:
        self._texts = texts
        self._llm = llm
        self._transcription = transcription
        self._guard = guard
        self._limits = limits

    async def describe(
        self,
        owner_id: UUID,
        document_id: UUID,
        path: Path,
        before_buying: Callable[[], Awaitable[None]],
    ) -> list[VideoPassage]:
        """Return the passages in order.

        `before_buying` is called before each paid request. It can stop us with an error.
        Raises UnreadableVideoError, TooExpensiveError, DailyLimitError or LLMError.
        """
        parts = await split_video(path, self._limits)
        speech = [self._plan_speech(owner_id, part) for part in parts]
        views = [self._plan_view(owner_id, part) for part in parts]
        # Speech first: its reservations are the largest, and now most of the budget is free.
        texts = await self._get_all(
            owner_id, document_id, [item for item in [*speech, *views] if item], before_buying
        )
        if not texts or set(texts.values()) <= {_NO_SPEECH, _NO_DESCRIPTION}:
            raise UnreadableVideoError("The video has no speech and shows nothing to describe.")
        return [
            VideoPassage(
                part.start,
                part.end,
                # The times are also in the text, so that an answer can name them.
                f"This passage is from a video, {format_time(part.start)} to "
                f"{format_time(part.end)}. AI models wrote down what can be heard and seen.\n"
                f"{texts[said.key] if said else _NO_SPEECH}\n"
                f"{texts[seen.key] if seen else _NO_DESCRIPTION}",
            )
            for part, said, seen in zip(parts, speech, views, strict=True)
        ]

    async def _get_all(
        self,
        owner_id: UUID,
        document_id: UUID,
        purchases: Sequence[_Purchase],
        before_buying: Callable[[], Awaitable[None]],
    ) -> dict[TextKey, str]:
        texts: dict[TextKey, str] = {}
        missing: list[_Purchase] = []
        for purchase in purchases:
            saved = await self._texts.find(owner_id, document_id, purchase.key)
            if saved is None:
                missing.append(purchase)
            else:
                texts[purchase.key] = saved
        if missing:
            needed = calculate_budget(purchase.cost for purchase in missing)
            logger.info(
                "video_texts_planned",
                reused=len(texts),
                missing=len(missing),
                expected_usd=f"{sum(purchase.cost.expected for purchase in missing):f}",
                needed_usd=f"{needed:f}",
            )
            # Better nothing than half of a video that nobody can search.
            await self._guard.check_total(owner_id, needed)
        for purchase in missing:
            await before_buying()
            texts[purchase.key] = await purchase.ask()
            await self._texts.save(document_id, purchase.key, texts[purchase.key])
        return texts

    def _plan_speech(self, owner_id: UUID, part: VideoPart) -> _Purchase | None:
        wav, seconds = part.sound, part.end - part.start
        if wav is None:
            return None

        async def ask() -> str:
            said = await self._transcription.transcribe(wav, seconds, user_id=owner_id)
            text = " ".join(remove_unusable(said).split())
            # An empty answer is an answer, too. Saving it means not to ask again.
            return f"Speech: {text[:_MAX_SPEECH_LENGTH]}" if text else _NO_SPEECH

        return _Purchase(
            TextKey(hashlib.sha256(wav).hexdigest(), self._transcription.model, _SPEECH_LABEL),
            self._transcription.estimate(seconds),
            ask,
        )

    def _plan_view(self, owner_id: UUID, part: VideoPart) -> _Purchase | None:
        if not part.pictures:  # the sound can be longer than the pictures
            return None
        prompt = get_prompt(DESCRIBE_VIDEO)
        times = ", ".join(format_time(picture.second) for picture in part.pictures)
        images = tuple(
            ImageInput(picture.jpeg, picture.width, picture.height) for picture in part.pictures
        )
        messages = [
            ChatMessage("system", prompt.render()),
            ChatMessage("user", f"Times of the pictures: {times}", images),
        ]

        async def ask() -> str:
            result = await self._llm.complete(
                messages,
                operation=OPERATION,
                user_id=owner_id,
                prompt=prompt,
                max_output_tokens=_MAX_OUTPUT_TOKENS,
            )
            # One part without a description is no reason to give up the whole video.
            return read_description(result) or _NO_DESCRIPTION

        return _Purchase(
            TextKey(_hash_pictures(part.pictures), self._llm.model, prompt.label),
            self._llm.estimate(messages, _MAX_OUTPUT_TOKENS),
            ask,
        )
