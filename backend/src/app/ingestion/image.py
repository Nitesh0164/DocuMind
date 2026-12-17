"""Starts app/ingestion/convert_image.py and reads its answer, within strict limits."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Base64Bytes, BaseModel, ConfigDict, Field, ValidationError

from app.core.logging import get_logger
from app.core.threads import run_in_thread
from app.ingestion.limits import ImageLimits
from app.ingestion.program import (
    ProgramTooSlowError,
    TooMuchOutputError,
    UnreadableFileError,
    run_program,
)

logger = get_logger(__name__)

IMAGE_LIMITS = ImageLimits()

Problem = Literal["damaged", "too_many_pixels"]
_DAMAGED = "The image is damaged. Open it, save it as a new PNG or JPG file and upload that one."


class UnreadableImageError(UnreadableFileError):
    pass


class CleanImage(BaseModel):
    """Two JPEG copies without any hidden details of the original."""

    model_config = ConfigDict(frozen=True)

    image: Annotated[Base64Bytes, Field(min_length=1, repr=False)]  # for the AI model
    width: Annotated[int, Field(ge=1)]
    height: Annotated[int, Field(ge=1)]
    thumbnail: Annotated[Base64Bytes, Field(min_length=1, repr=False)]  # for the browser


class _Problem(BaseModel):
    problem: Problem


def _read_answer(output: bytes) -> CleanImage | _Problem:
    if output.startswith(b'{"problem"'):
        return _Problem.model_validate_json(output)
    return CleanImage.model_validate_json(output)


async def convert_image(path: Path, limits: ImageLimits = IMAGE_LIMITS) -> CleanImage:
    """Return small, clean copies of a PNG or JPG file, or raise UnreadableImageError."""
    try:
        output = await run_program("app.ingestion.convert_image", path, limits)
        answer = await run_in_thread(_read_answer, output)
    except ProgramTooSlowError:
        logger.warning("image_program_too_slow")
        raise UnreadableImageError("Reading the image took too long.") from None
    except (TooMuchOutputError, ValidationError):  # empty after a crash
        logger.warning("image_program_failed")
        raise UnreadableImageError("The image could not be read.") from None
    if isinstance(answer, _Problem):
        logger.info("image_refused", problem=answer.problem)
        if answer.problem == "damaged":
            raise UnreadableImageError(_DAMAGED)
        raise UnreadableImageError(
            f"The image has more than {limits.max_pixels // 1_000_000} million pixels. "
            "Make it smaller and upload it again."
        )
    # The size decides how much we reserve for the AI model, so it must be right.
    if max(answer.width, answer.height) > limits.max_side:
        raise RuntimeError("The image program gave an impossible answer")
    logger.info("image_converted", width=answer.width, height=answer.height)
    return answer
