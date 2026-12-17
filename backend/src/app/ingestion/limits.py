"""How much work one file may cause."""

import sys
from dataclasses import dataclass

CHUNK_TOKENS = 512
OVERLAP_TOKENS = 64
MEGABYTE = 1024 * 1024


@dataclass(frozen=True)
class PdfLimits:
    max_pages: int
    # About what the daily limit of one user can pay for, if the text is English.
    max_text_bytes: int = 5 * MEGABYTE
    max_output_bytes: int = 32 * MEGABYTE  # text, token numbers and JSON together
    memory_bytes: int = 1024 * MEGABYTE
    seconds: int = 60


@dataclass(frozen=True)
class ImageLimits:
    # A file of a few kilobytes can unpack to gigabytes. Phones take up to 50 million pixels.
    max_pixels: int = 64_000_000
    # The longest side of the copy for the AI model. More pixels would cost more tokens.
    max_side: int = 1536
    thumbnail_side: int = 480  # sharp at 240 px on a screen with double density
    max_output_bytes: int = 16 * MEGABYTE
    memory_bytes: int = 1024 * MEGABYTE
    seconds: int = 30


@dataclass(frozen=True)
class VideoLimits:
    max_seconds: int
    frame_seconds: int = 5  # one picture for each 5 seconds
    window_seconds: int = 30  # what one passage covers, and so how exact a citation is
    max_pixels: int = 36_000_000  # per picture: 8K, the largest size that cameras use
    # The longest side of a picture for the AI model. There are up to seven per request, so
    # they are smaller than single images.
    max_side: int = 768
    max_output_bytes: int = 64 * MEGABYTE
    memory_bytes: int = 1024 * MEGABYTE  # for us, and the same again for ffmpeg
    seconds: int = 120


Limits = PdfLimits | ImageLimits | VideoLimits


def limit_resources(limits: Limits) -> None:
    """Ask the operating system to stop us. Windows cannot, but the worker runs on Linux.

    Programs that we start, such as ffmpeg, get the same limits.
    """
    if sys.platform != "win32":
        import resource

        for kind, amount in (
            (resource.RLIMIT_AS, limits.memory_bytes),
            (resource.RLIMIT_CPU, limits.seconds),
            (resource.RLIMIT_FSIZE, 0),  # write no files
            (resource.RLIMIT_CORE, 0),
        ):
            resource.setrlimit(kind, (amount, amount))
