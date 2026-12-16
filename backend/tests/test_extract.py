"""Tests for the program that reads PDFs. Here it runs inside the test process."""

import re
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

from app.ingestion import extract as extract_module
from app.ingestion.extract import run, split_sentences
from app.ingestion.limits import PdfLimits
from app.llm.tokenizer import load_tokenizer
from tests.files import make_pdf

LIMITS = PdfLimits(max_pages=20)
PAGES = [" ".join(f"Sentence {i} on page {page}." for i in range(60)) for page in (1, 2, 3, 4)]


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "file.pdf"


def extract(path: Path, content: bytes, limits: PdfLimits = LIMITS) -> dict[str, Any]:
    path.write_bytes(content)
    return run(path, limits)


def words(text: str) -> list[str]:
    return text.split()


def test_every_word_arrives_with_its_page(path: Path) -> None:
    answer = extract(path, make_pdf([*PAGES, ""]))

    assert answer["pages_without_text"] == 1
    for number, page in enumerate(PAGES, start=1):
        chunks = [c["text"] for c in answer["chunks"] if c["page"] == number]
        assert set(words(" ".join(chunks))) == set(words(page))
    assert [c["page"] for c in answer["chunks"]] == sorted(c["page"] for c in answer["chunks"])


def test_chunks_are_small_and_overlap(path: Path) -> None:
    tokenize = load_tokenizer()
    (first, second, *_) = extract(path, make_pdf([" ".join(PAGES)]))["chunks"]

    for chunk in (first, second):
        assert chunk["tokens"] == tokenize(chunk["text"])
        assert len(chunk["tokens"]) <= 512
    start = " ".join(words(second["text"])[:5])
    shared = " ".join(words(first["text"])).partition(start)
    assert shared[1]
    assert 0 < len(tokenize(shared[1] + shared[2])) <= 64


@pytest.mark.parametrize(
    "text",
    [
        "One. Two! Three?\n\nFour",
        "यह पहला है। यह दूसरा है।",
        "no end",
        "\n\n \n",
        "",
        "a.b.c 3.14 www.example.com",
    ],
)
def test_sentences_lose_nothing(text: str) -> None:
    assert "".join(split_sentences(text)) == text


def test_hindi_and_english_sentences_are_found() -> None:
    assert len(split_sentences("यह पहला है। यह दूसरा है।")) == 2
    assert len(split_sentences("Pi is 3.14. Yes!")) == 2


def test_special_words_of_the_model_are_normal_text() -> None:
    assert len(load_tokenizer()("<|endoftext|>")) > 1


def test_text_without_spaces_still_fits(path: Path) -> None:
    answer = extract(path, make_pdf(["x9Qz" * 1500]))

    assert all(len(chunk["tokens"]) <= 512 for chunk in answer["chunks"])


# --- Damaged files ---


def damage_page_text(pdf: bytes) -> bytes:
    """Change some bytes in the middle of a compressed page."""
    starts = [m.end() for m in re.finditer(rb"(?<!end)stream\r?\n", pdf)]
    longest = max(starts, key=lambda start: pdf.index(b"endstream", start) - start)
    return pdf[: longest + 60] + b"\xff" * 20 + pdf[longest + 80 :]


def test_silent_loss_of_text_is_noticed(path: Path) -> None:
    """The worst case: the library reports a healthy file, but a page is almost empty."""
    broken = damage_page_text(make_pdf(PAGES))
    path.write_bytes(broken)
    pymupdf = import_module("pymupdf")
    with pymupdf.open(path) as document:
        lengths = [len(page.get_text()) for page in document]
        assert not document.is_repaired
    assert min(lengths) < max(lengths) / 2  # so the test file really shows the problem

    assert extract(path, broken) == {"problem": "damaged"}


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(lambda pdf: pdf[: len(pdf) // 2], id="half of the file"),
        pytest.param(lambda pdf: pdf[:-200], id="end missing"),
        pytest.param(lambda pdf: pdf.replace(b"/Count 4", b"/Count 9"), id="pages missing"),
        pytest.param(lambda pdf: pdf.replace(b"/Count 4", b"/Count 1"), id="pages hidden"),
        pytest.param(lambda pdf: b"%PDF-1.7\nhello", id="no PDF at all"),
        pytest.param(lambda pdf: b"", id="empty"),
    ],
)
def test_damaged_file_is_refused(path: Path, broken: Any) -> None:  # noqa: ANN401
    pdf = make_pdf(PAGES)
    assert broken(pdf) != pdf

    assert extract(path, broken(pdf)) == {"problem": "damaged"}


def test_repaired_file_is_refused_without_any_message(
    path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newer version of the library could word its messages differently."""
    monkeypatch.setattr(extract_module, "_SIGNS_OF_DAMAGE", re.compile("never found"))

    assert extract(path, make_pdf(PAGES)[:-200]) == {"problem": "damaged"}


def test_harmless_extra_bytes_are_accepted(path: Path) -> None:
    assert "chunks" in extract(path, b"junk\n" + make_pdf(PAGES) + b"\n<!-- junk -->")


# --- Other reasons to refuse ---


def test_password(path: Path) -> None:
    aes = import_module("pymupdf").PDF_ENCRYPT_AES_256

    locked = make_pdf(PAGES, encryption=aes, user_pw="u", owner_pw="o")
    assert extract(path, locked) == {"problem": "password"}
    # Only printing or changing is restricted. Everybody can open and read it.
    assert "chunks" in extract(path, make_pdf(PAGES, encryption=aes, user_pw="", owner_pw="o"))


def test_number_of_pages(path: Path) -> None:
    pdf = make_pdf(PAGES)

    assert "chunks" in extract(path, pdf, PdfLimits(max_pages=4))
    assert extract(path, pdf, PdfLimits(max_pages=3)) == {"problem": "too_many_pages"}


def test_amount_of_text_is_refused_and_not_cut_off(path: Path) -> None:
    limits = PdfLimits(max_pages=20, max_text_bytes=3000)

    assert extract(path, make_pdf(PAGES), limits) == {"problem": "too_much_text"}


def test_no_text(path: Path) -> None:
    assert extract(path, make_pdf(["", " "])) == {"problem": "no_text"}
