"""Starts app/ingestion/convert_video.py and reads its answer, within strict limits."""

from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Base64Bytes, BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.logging import get_logger
from app.core.threads import run_in_thread
from app.ingestion.limits import VideoLimits
from app.ingestion.program import (
    ProgramTooSlowError,
    TooMuchOutputError,
    UnreadableFileError,
    run_program,
)

logger = get_logger(__name__)

Problem = Literal["damaged", "too_long"]
# ffmpeg does not say if a file is damaged, or if it needs more memory than we allow.
_UNREADABLE = "The video could not be read. Save it as a new MP4 file with at most 1080p."


class UnreadableVideoError(UnreadableFileError):
    pass


class Picture(BaseModel):
    model_config = ConfigDict(frozen=True)

    second: Annotated[int, Field(ge=0)]  # of the video
    jpeg: Annotated[Base64Bytes, Field(min_length=1, repr=False)]
    width: Annotated[int, Field(ge=1)]
    height: Annotated[int, Field(ge=1)]


class VideoPart(BaseModel):
    """About 30 seconds of a video."""

    model_config = ConfigDict(frozen=True)

    start: Annotated[float, Field(ge=0)]  # seconds
    end: float
    sound: Annotated[Base64Bytes | None, Field(repr=False)]  # a WAV file. None: silence
    pictures: tuple[Picture, ...]  # those that differ from each other

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if self.end <= self.start:
            raise ValueError("A part must end after its start")
        return self


class _Answer(BaseModel):
    problem: Problem | None = None
    parts: list[VideoPart] = []


async def split_video(path: Path, limits: VideoLimits) -> list[VideoPart]:
    """Return the parts of an MP4 file in order, or raise UnreadableVideoError."""
    try:
        output = await run_program("app.ingestion.convert_video", path, limits)
        answer = await run_in_thread(_Answer.model_validate_json, output)
    except ProgramTooSlowError:
        logger.warning("video_program_too_slow")
        raise UnreadableVideoError(
            "Reading the video took too long. Save it with a lower resolution."
        ) from None
    except (TooMuchOutputError, ValidationError):  # empty after a crash
        logger.warning("video_program_failed")
        raise UnreadableVideoError(_UNREADABLE) from None
    if answer.problem is not None:
        logger.info("video_refused", problem=answer.problem)
        if answer.problem == "damaged":
            raise UnreadableVideoError(_UNREADABLE)
        raise UnreadableVideoError(
            f"The video is longer than {limits.max_seconds} seconds. Split it into parts."
        )
    # These numbers decide how much we reserve for the AI models, so they must be right.
    if (
        not answer.parts
        or answer.parts[-1].end > limits.max_seconds + 1
        or any(
            max(picture.width, picture.height) > limits.max_side
            for part in answer.parts
            for picture in part.pictures
        )
    ):
        raise RuntimeError("The video program gave an impossible answer")
    logger.info(
        "video_split",
        parts=len(answer.parts),
        seconds=answer.parts[-1].end,
        silent_parts=sum(part.sound is None for part in answer.parts),
        pictures=sum(len(part.pictures) for part in answer.parts),
    )
    return answer.parts
