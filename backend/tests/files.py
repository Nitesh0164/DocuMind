"""Small files for upload tests."""

import os
from collections.abc import Sequence
from importlib import import_module
from pathlib import Path

PDF = b"%PDF-1.7\n%small test file\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 20
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 20
MP4 = b"\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41" + b"\x00" * 20


def link_folder(link: Path, target: Path) -> None:
    """Create a link to a folder. Windows allows normal links only to administrators, but
    a "junction", which does the same for folders, to everybody."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def all_files(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


def make_pdf(pages: Sequence[str], **options: object) -> bytes:
    """A real PDF with one text per page."""
    pymupdf = import_module("pymupdf")  # it has no types
    with pymupdf.open() as document:
        for text in pages:
            document.new_page().insert_textbox((50, 50, 550, 800), text, fontsize=8)
        content: bytes = document.tobytes(deflate=True, **options)
    return content
