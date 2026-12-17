"""Starts app/ingestion/extract.py and reads its answer, within strict limits."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.logging import get_logger
from app.core.threads import run_in_thread
from app.ingestion.limits import CHUNK_TOKENS, PdfLimits
from app.ingestion.program import (
    ProgramTooSlowError,
    TooMuchOutputError,
    UnreadableFileError,
    run_program,
)

logger = get_logger(__name__)

Problem = Literal["damaged", "password", "too_many_pages", "too_much_text", "no_text"]


class UnreadablePdfError(UnreadableFileError):
    pass


class PdfChunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: Annotated[int, Field(ge=1)]
    text: Annotated[str, Field(min_length=1)]
    tokens: Annotated[list[Annotated[int, Field(ge=0)]], Field(min_length=1)]


class _Answer(BaseModel):
    problem: Problem | None = None
    chunks: list[PdfChunk] = []
    pages_without_text: int = 0


def _explain(problem: Problem, limits: PdfLimits) -> str:
    match problem:
        case "damaged":
            return (
                "The PDF is damaged, so parts of it could be missing. "
                "Open it, save it as a new PDF and upload that one."
            )
        case "password":
            return "The PDF is protected with a password. Remove it and upload the file again."
        case "too_many_pages":
            return f"The PDF has more than {limits.max_pages} pages. Split it into parts."
        case "too_much_text":
            return "The PDF contains too much text. Split it into parts."
        case "no_text":
            return "The PDF contains no text. Scanned pages cannot be read."


async def extract_chunks(path: Path, limits: PdfLimits) -> list[PdfChunk]:
    """Return the chunks of a PDF in reading order, or raise UnreadablePdfError."""
    try:
        output = await run_program("app.ingestion.extract", path, limits)
    except ProgramTooSlowError:
        logger.warning("pdf_program_too_slow")
        raise UnreadablePdfError("Reading the PDF took too long. Split it into parts.") from None
    except TooMuchOutputError:
        raise UnreadablePdfError(_explain("too_much_text", limits)) from None
    try:
        # In a thread, because this can be many megabytes.
        answer = await run_in_thread(_Answer.model_validate_json, output)
    except ValidationError:
        # Empty after a crash, or cut off when the memory was used up.
        logger.warning("pdf_program_failed", output_bytes=len(output))
        raise UnreadablePdfError("The PDF could not be read.") from None
    if answer.problem is not None:
        logger.info("pdf_refused", problem=answer.problem)
        raise UnreadablePdfError(_explain(answer.problem, limits))
    if not answer.chunks or any(len(chunk.tokens) > CHUNK_TOKENS for chunk in answer.chunks):
        raise RuntimeError("The PDF program gave an impossible answer")
    logger.info(
        "pdf_extracted",
        chunks=len(answer.chunks),
        # Blank pages are normal. Many of them can mean that the PDF is partly scanned.
        pages_without_text=answer.pages_without_text,
    )
    return answer.chunks
