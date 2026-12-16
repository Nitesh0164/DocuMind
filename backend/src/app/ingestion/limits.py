"""How much work one PDF may cause."""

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
