"""Builds the sample PDFs from the Markdown files in sample_data/source.

Run it from the folder backend, which has the needed library:

    uv run python ../sample_data/build_pdfs.py

It understands only what the sources use: headings, paragraphs and tables. After a change,
facts can move to another page, so run tests/test_eval_questions.py as well.
"""

import html
import io
import re
from importlib import import_module
from itertools import groupby
from pathlib import Path
from typing import Any

pymupdf: Any = import_module("pymupdf")  # it has no types

FOLDER = Path(__file__).parent
TITLES = {
    "employee-handbook": "Employee Handbook, version 7.2",
    "product-manual": "CL-400 Series Product Manual, revision 9",
    "security-policy": "Information Security Policy, version 4.1",
}
CSS = """
body { font-family: sans-serif; font-size: 11pt; line-height: 1.5 }
h1 { font-size: 17pt; margin: 14pt 0 6pt }
h2 { font-size: 12.5pt; margin: 10pt 0 3pt }
p { margin: 0 0 7pt }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 9pt }
td, th { border: 0.5px solid #999; padding: 3pt 5pt; text-align: left; font-size: 10pt }
"""


def table_to_html(lines: list[str]) -> str:
    """The first line is the header. The second one only separates it, as in |---|---|."""
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    if any(len(row) != len(rows[0]) for row in rows):
        raise ValueError(f"Rows of different length in the table {lines[0]}")
    del rows[1]
    tags = ["th"] + ["td"] * (len(rows) - 1)
    body = "".join(
        "<tr>" + "".join(f"<{tag}>{cell}</{tag}>" for cell in row) + "</tr>"
        for tag, row in zip(tags, rows, strict=True)
    )
    return f"<table>{body}</table>"


def to_html(markdown: str) -> str:
    lines = [line for line in html.escape(markdown, quote=False).splitlines() if line]
    parts = []
    for is_table, group in groupby(lines, key=lambda line: line.startswith("|")):
        if is_table:
            parts.append(table_to_html(list(group)))
            continue
        for line in group:
            marks, _, title = line.partition(" ")
            if marks in ("#", "##"):
                parts.append(f"<h{len(marks)}>{title}</h{len(marks)}>")
            else:
                parts.append(f"<p>{line}</p>")
    # The font joins letters such as "fi" into one character. A span between them stops that.
    return re.sub(r"f(?=[fil])", "<span>f</span>", "".join(parts))


def build(name: str, title: str) -> None:
    page_size = pymupdf.paper_rect("a4")
    markdown = (FOLDER / "source" / f"{name}.md").read_text(encoding="utf-8")
    story = pymupdf.Story(to_html(markdown), user_css=CSS)
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    more = True
    while more:
        device = writer.begin_page(page_size)
        more, _ = story.place(page_size + (62, 60, -62, -66))  # the margins
        story.draw(device)
        writer.end_page()
    writer.close()

    with pymupdf.open("pdf", buffer.getvalue()) as document:
        for number, page in enumerate(document, start=1):
            footer = f"Tavrel Instruments  |  {title}  |  Page {number}"
            page.insert_text((62, page_size.y1 - 36), footer, fontsize=8, color=(0.35,) * 3)
        document.set_metadata(
            {
                "title": title,
                "author": "Tavrel Instruments (fictional)",
                "subject": "Fictional sample document for evals",
            }
        )
        document.subset_fonts()
        content = document.tobytes(garbage=4, deflate=True, no_new_id=True)
    (FOLDER / f"{name}.pdf").write_bytes(content)


if __name__ == "__main__":
    for name, title in TITLES.items():
        build(name, title)
