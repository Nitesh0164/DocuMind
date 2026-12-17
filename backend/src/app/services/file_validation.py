"""Decides if an uploaded file is safe to keep.

PDFs and images are recognised by their first bytes, but not opened: a damaged or hostile
file could crash the API. The worker opens them later (Phases 3.2 to 6.2).
"""

import os
import shutil
import subprocess
import unicodedata
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ValidationError

from app.core.exceptions import AppError
from app.core.logging import get_logger
from app.ingestion.convert_video import ONLY_THIS_MP4
from app.models import ContentType

logger = get_logger(__name__)

# How much of the start of a file detect_format needs.
HEAD_BYTES = 32
MAX_FILENAME_LENGTH = 255  # documents.filename

# Reading the description of a video takes well under a second. But the first start of ffprobe
# from a slow disk has taken more than 10 seconds.
_FFPROBE_TIMEOUT_SECONDS = 30
_VARIABLES_FOR_FFPROBE = ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH")

# The kinds of MP4 that cameras, phones and editors write. Others share the same first
# bytes but are something else, such as HEIC photos.
_MP4_BRANDS = {
    *(b"isom", b"iso2", b"iso3", b"iso4", b"iso5", b"iso6", b"iso7", b"iso8", b"iso9"),
    *(b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV", b"dash"),
}

# Invisible characters that change the reading direction. They can make "fdp.exe" look
# like "exe.pdf".
_DIRECTION_MARKS = {*"\u200e\u200f\u061c", *"\u202a\u202b\u202c\u202d\u202e"} | {
    *"\u2066\u2067\u2068\u2069"
}


class UnsupportedFileError(AppError):
    status_code = HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    code = "unsupported_file_type"


class InvalidVideoError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_video"


class VideoCheckTimeoutError(AppError):
    """We do not know if the video is good. So this is our problem, not a damaged file."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "video_check_timeout"


@dataclass(frozen=True)
class FileFormat:
    type: ContentType
    extensions: frozenset[str]


PDF = FileFormat(ContentType.PDF, frozenset({".pdf"}))
PNG = FileFormat(ContentType.IMAGE, frozenset({".png"}))
JPEG = FileFormat(ContentType.IMAGE, frozenset({".jpg", ".jpeg"}))
MP4 = FileFormat(ContentType.VIDEO, frozenset({".mp4"}))


def clean_filename(raw: str) -> str:
    """Make a name safe to show. It is never used as a path."""
    name = unicodedata.normalize("NFC", raw).replace("\\", "/").rpartition("/")[2]
    name = "".join(
        character
        for character in name
        # Cc: control characters, such as line breaks. Cs: halves of characters.
        if unicodedata.category(character) not in ("Cc", "Cs") and character not in _DIRECTION_MARKS
    ).strip()
    extension = PurePosixPath(name).suffix
    if len(name) > MAX_FILENAME_LENGTH and len(extension) < MAX_FILENAME_LENGTH:
        name = name[: MAX_FILENAME_LENGTH - len(extension)] + extension
    return name[:MAX_FILENAME_LENGTH]


def detect_format(head: bytes) -> FileFormat | None:
    """Recognise a file by its first bytes. Its name and claimed type can be wrong."""
    if head.startswith(b"%PDF-"):
        return PDF
    if head.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
        return PNG
    if head.startswith(b"\xff\xd8\xff"):
        return JPEG
    if head[4:8] == b"ftyp" and head[8:12] in _MP4_BRANDS:
        return MP4
    return None


def check_format(head: bytes, filename: str) -> FileFormat:
    detected = detect_format(head)
    if detected is None:
        raise UnsupportedFileError("Only PDF, PNG, JPG and MP4 files are supported")
    if PurePosixPath(filename).suffix.lower() not in detected.extensions:
        raise UnsupportedFileError("The file name does not match the content of the file")
    return detected


class _Disposition(BaseModel):
    attached_pic: int = 0  # 1: only a cover picture, as in music files


class _Stream(BaseModel):
    codec_type: str = ""
    duration: float | None = None  # seconds
    disposition: _Disposition = _Disposition()


class _ProbeResult(BaseModel):
    streams: list[_Stream] = []


def check_video(path: Path, max_seconds: int) -> None:
    """Refuse a file without a video track, or one that is too long. Blocks: use a thread."""
    streams = _probe(path).streams
    if not any(s.codec_type == "video" and not s.disposition.attached_pic for s in streams):
        raise InvalidVideoError("The file contains no video")
    durations = [s.duration for s in streams if s.codec_type in ("video", "audio")]
    # Written as "not (... <= ...)" so that a missing or strange value is refused as well.
    if not all(d is not None and 0 < d <= max_seconds for d in durations):
        raise InvalidVideoError(f"The video must be at most {max_seconds} seconds long")


def _probe(path: Path) -> _ProbeResult:
    """Ask ffprobe about the tracks. It is a separate program, so a crash stays there."""
    program = shutil.which("ffprobe")
    if program is None:
        raise RuntimeError("ffprobe is not installed")
    command = [
        program,
        *("-v", "error"),
        *ONLY_THIS_MP4,
        "-nofind_stream_info",  # read only the description of the tracks, decode nothing
        *("-show_entries", "stream=codec_type,duration:stream_disposition=attached_pic"),
        *("-of", "json"),
        *("-i", str(path)),
    ]
    try:
        # A list of arguments and no shell, so nothing in them can become a command.
        result = subprocess.run(  # noqa: S603
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=_FFPROBE_TIMEOUT_SECONDS,  # run() then kills ffprobe and waits for its end
            check=True,
            # Our own variables contain secrets, so ffprobe gets only these.
            env={name: os.environ[name] for name in _VARIABLES_FOR_FFPROBE if name in os.environ},
        )
        return _ProbeResult.model_validate_json(result.stdout)
    except subprocess.TimeoutExpired:
        logger.warning("video_check_timeout", seconds=_FFPROBE_TIMEOUT_SECONDS)
        raise VideoCheckTimeoutError(
            "Checking the video took too long. This does not mean that it is damaged. "
            "Please upload it again."
        ) from None
    except (subprocess.SubprocessError, ValidationError) as error:
        logger.warning("video_unreadable", error_type=type(error).__name__)
        raise InvalidVideoError("The video is damaged or cannot be read") from None
