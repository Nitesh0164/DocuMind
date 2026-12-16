"""Checks evals/questions.json against the PDFs in sample_data. Nothing is sent anywhere."""

from collections import Counter
from functools import cache
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict, TypeAdapter

from app.ingestion.extract import read_pages
from app.ingestion.limits import PdfLimits

ROOT = Path(__file__).parents[2]
PDFS = sorted((ROOT / "sample_data").glob("*.pdf"))


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str
    page: int
    quote: str


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: Literal["single", "reworded", "multi", "unanswerable"]
    question: str
    answer: str | None
    sources: list[Source]


QUESTIONS = TypeAdapter(list[Question]).validate_json(
    (ROOT / "evals" / "questions.json").read_bytes()
)
SOURCES = [
    pytest.param(source, id=f"{question.id}-{number}")
    for question in QUESTIONS
    for number, source in enumerate(question.sources, start=1)
]


def one_line(text: str) -> str:
    """Line breaks depend on the layout of the page, so they do not count."""
    return " ".join(text.split())


@cache
def read_all_pages() -> dict[tuple[str, int], str]:
    """The text as the app reads it, by file name and page."""
    return {
        (pdf.name, number): one_line(text)
        for pdf in PDFS
        for number, text in enumerate(read_pages(pdf, PdfLimits(max_pages=50)), start=1)
    }


def test_number_of_questions() -> None:
    assert Counter(question.type for question in QUESTIONS) == {
        "single": 8,
        "reworded": 4,
        "multi": 3,
        "unanswerable": 5,
    }
    assert len({question.id for question in QUESTIONS}) == 20
    assert len({question.question for question in QUESTIONS}) == 20


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda question: question.id)
def test_answer_and_sources_fit_the_type(question: Question) -> None:
    pages = {(source.file, source.page) for source in question.sources}

    assert len(pages) == {"multi": 2, "unanswerable": 0}.get(question.type, 1)
    assert len(question.sources) == len(pages)
    assert (question.answer is None) == (question.type == "unanswerable")
    assert question.question.strip()
    assert question.answer is None or question.answer.strip()


@pytest.mark.parametrize("source", SOURCES)
def test_quote_is_on_its_page_and_on_no_other(source: Source) -> None:
    assert len(source.quote) >= 20
    found = [place for place, text in read_all_pages().items() if source.quote in text]

    assert found == [(source.file, source.page)]


def test_documents_can_be_committed() -> None:
    """The pre-commit hook refuses larger files."""
    assert len(PDFS) == 3
    assert 30 <= len(read_all_pages()) <= 40
    assert all(pdf.stat().st_size < 1024 * 1024 for pdf in PDFS)
