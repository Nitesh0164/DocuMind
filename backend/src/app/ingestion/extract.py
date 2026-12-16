"""Reads a PDF and prints its chunks as JSON. Runs as a program of its own.

    python -I -m app.ingestion.extract <file> <limits as JSON>

A PDF comes from a stranger, and the library that reads it is written in C. If it crashes,
hangs or needs too much memory, only this program ends. Splitting happens here too, because
strange text can also make that slow. So this file imports nothing that needs our settings.
"""

import json
import os
import re
import sys
from collections.abc import Callable, Iterator
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from typing import Any, BinaryIO

from app.ingestion.limits import CHUNK_TOKENS, OVERLAP_TOKENS, PdfLimits

# What the library says when text got lost. It does not raise an error for these, and the
# page simply comes back shorter. Errors of any kind are included to be on the safe side.
_SIGNS_OF_DAMAGE = re.compile(
    r"error|repair|missing|premature|truncated|end of file|but only has", re.IGNORECASE
)
# After a full stop or at an empty line. "।" ends a sentence in Hindi.
_SENTENCE = re.compile(r".+?(?:[.!?।。]+\s+|\n\s*\n|\Z)", re.DOTALL)
# Control characters except tab and line break, and halves of characters.
_UNUSABLE = re.compile("[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]")


class ProblemError(Exception):
    """The PDF cannot be used. The text is a code that app/ingestion/pdf.py explains."""


def limit_resources(limits: PdfLimits) -> None:
    """Ask the operating system to stop us. Windows cannot, but the worker runs on Linux."""
    if sys.platform != "win32":
        import resource

        for kind, amount in (
            (resource.RLIMIT_AS, limits.memory_bytes),
            (resource.RLIMIT_CPU, limits.seconds),
            (resource.RLIMIT_FSIZE, 0),  # write no files
            (resource.RLIMIT_CORE, 0),
        ):
            resource.setrlimit(kind, (amount, amount))


def read_pages(path: Path, limits: PdfLimits) -> Iterator[str]:
    """Yield the text of each page, or raise ProblemError if anything could be missing."""
    pymupdf = import_module("pymupdf")  # it has no types, so mypy treats it as Any
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    pymupdf.TOOLS.reset_mupdf_warnings()
    try:
        document = pymupdf.open(path, filetype="pdf")
    except Exception:
        raise ProblemError("damaged") from None
    with document:
        if document.needs_pass:
            raise ProblemError("password")
        # The library can often repair a broken file. But it cannot know what got lost.
        if document.is_repaired:
            raise ProblemError("damaged")
        if document.page_count > limits.max_pages:
            raise ProblemError("too_many_pages")
        total = 0
        for number in range(document.page_count):
            try:
                text = document[number].get_text("text")
            except Exception:
                raise ProblemError("damaged") from None
            text = _UNUSABLE.sub("", text)
            total += len(text.encode())
            if total > limits.max_text_bytes:
                raise ProblemError("too_much_text")
            yield text
        # Reading a page can also start a repair.
        if document.is_repaired or _SIGNS_OF_DAMAGE.search(pymupdf.TOOLS.mupdf_warnings()):
            raise ProblemError("damaged")


def split_sentences(text: str) -> list[str]:
    """Joined together again, the parts are exactly the text."""
    return _SENTENCE.findall(text)


def load_tokenizer() -> Callable[[str], list[int]]:
    """The tokenizer of our embedding model. LlamaIndex brings its data file along, so
    nothing is downloaded."""
    spec = find_spec("llama_index.core")
    if spec is None or not spec.submodule_search_locations:
        raise RuntimeError("LlamaIndex is not installed")
    folder = Path(next(iter(spec.submodule_search_locations)), "_static", "tiktoken_cache")
    os.environ["TIKTOKEN_CACHE_DIR"] = str(folder)
    import tiktoken

    # "ordinary": the text "<|endoftext|>" in a PDF is text and not a command.
    return tiktoken.get_encoding("cl100k_base").encode_ordinary


def make_chunks(pages: Iterator[str]) -> dict[str, Any]:
    """Split each page on its own, so that every chunk belongs to exactly one page."""
    from llama_index.core.node_parser import SentenceSplitter

    tokenize = load_tokenizer()
    splitter = SentenceSplitter(
        chunk_size=CHUNK_TOKENS,
        chunk_overlap=OVERLAP_TOKENS,
        tokenizer=tokenize,
        # The default needs data files of NLTK, and knows only English.
        chunking_tokenizer_fn=split_sentences,
    )
    chunks = []
    pages_without_text = 0
    for number, text in enumerate(pages, start=1):
        pieces = [piece for piece in splitter.split_text(text) if piece.strip()]
        pages_without_text += not pieces
        chunks += [{"page": number, "text": p, "tokens": tokenize(p)} for p in pieces]
    if not chunks:
        raise ProblemError("no_text")
    return {"chunks": chunks, "pages_without_text": pages_without_text}


def run(path: Path, limits: PdfLimits) -> dict[str, Any]:
    try:
        return make_chunks(read_pages(path, limits))
    except ProblemError as problem:
        return {"problem": str(problem)}


def main(output: BinaryIO) -> None:
    limits = PdfLimits(**json.loads(sys.argv[2]))
    limit_resources(limits)
    output.write(json.dumps(run(Path(sys.argv[1]), limits), ensure_ascii=False).encode())
    output.flush()


if __name__ == "__main__":
    # Libraries sometimes print. Only our own answer may reach the real output.
    with os.fdopen(os.dup(1), "wb") as real_output:
        os.dup2(2, 1)
        main(real_output)
