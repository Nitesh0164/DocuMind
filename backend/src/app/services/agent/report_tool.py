"""The report tool: the model hands in findings, and our code writes the report.

The model does not write the document. It calls generate_report with a list of short
sentences, each with the numbers of its sources. Everything else is done here:

1. A finding is kept only if it names a source that a tool result of this run has shown.
2. Its text is turned into plain text: no link, no image, no HTML, no formatting.
3. The headings, the list of sources and the limits of the report are written by this code,
   from what the run really did. The model cannot invent a source or hide a gap.

So the report is Markdown that is safe to show and to save as a file. It is the answer of
the run: no further model call follows, and a run can have only one.
"""

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Annotated
from urllib.parse import quote

from pydantic import Field, StringConstraints

from app.services.agent.run import AgentRun, Source
from app.services.agent.tools import (
    Arguments,
    FinalAnswer,
    Tool,
    ToolOutcome,
    ToolRefusedError,
    to_json,
)
from app.services.citations import split_citations

# Wide limits: a call that breaks one is lost as a whole. The description asks for less.
MAX_FINDINGS = 20
MAX_MISSING = 8
ITEM_CHARACTERS = 600

# Characters that do something unseen: control characters, and those that change the
# direction of the text, which can make a line read differently from what it says.
_UNSEEN = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
# An address that a Markdown viewer would turn into a link by itself.
_ADDRESS = re.compile(r"(?i)\b(?:[a-z][a-z0-9+.-]*://|www\.)\S+")
# Each of these can start formatting, a link, an image or HTML. With a backslash in front,
# Markdown shows the character itself. "!" is not here: it only does something in front
# of "[", which is in the list.
_SPECIAL = re.compile(r"([\\`*_\[\]<>#~])")
_SPACE_BEFORE_MARK = re.compile(r"\s+([.,;:!?])")
# What still looks like a citation after the real ones were taken out, such as [ 7 ] or [1-3].
_LIKE_A_CITATION = re.compile(r"\[[\d\s,.;:–-]+\]")

Item = Annotated[str, StringConstraints(min_length=1, max_length=ITEM_CHARACTERS)]


def plain(text: str) -> str:
    """One line that Markdown shows letter by letter, whoever wrote the text."""
    text = " ".join(_UNSEEN.sub(" ", text).split())
    text = _ADDRESS.sub("(link removed)", text)
    return _SPECIAL.sub(r"\\\1", text)


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def describe(source: Source) -> str:
    """One source for the list at the end. Written from what we stored, not by the model."""
    if source.kind == "web":
        title = plain(source.title or "") or "Web page"
        url = source.url or ""
        if not url.startswith(("http://", "https://")):
            return f"Web page: {title}"
        # In <...> every viewer shows the address as it is. It must hold none of <, > or
        # a space, so those are written as %3C, %3E and %20.
        return f"Web page: {title} <{quote(url, safe=':/?#[]@!$&()*+,;=%~._-')}>"
    name = plain(source.filename or "")
    if source.kind == "summary":
        return f"Summary of {name}"
    if source.page is not None:
        return f"{name}, page {source.page}"
    if source.start_seconds is not None and source.end_seconds is not None:
        return f"{name}, from {clock(source.start_seconds)} to {clock(source.end_seconds)}"
    return name


def render_report(
    question: str,
    findings: Sequence[tuple[str, Sequence[int]]],
    missing: Sequence[str],
    cited: Sequence[Source],
    limits: Sequence[str],
) -> str:
    """Put the checked parts together. Every text must already be plain()."""
    lines = ["# Report", "", f"**Question:** {question}", "", "## Findings", ""]
    for text, numbers in findings:
        lines.append(f"- {text} " + "".join(f"[{number}]" for number in numbers))
    if missing:
        lines += ["", "## Not found in the sources", ""]
        lines.append("No source that was read answers these points:")
        lines.append("")
        lines += [f"- {text}" for text in missing]
    lines += ["", "## Sources", ""]
    # Not a numbered list: Markdown would count 1, 2, 3 where the numbers are 1, 4, 7.
    lines += [f"- [{source.number}] {describe(source)}" for source in cited]
    lines += ["", "## About this report", ""]
    lines += [f"- {limit}" for limit in limits]
    return "\n".join(lines) + "\n"


class ReportArguments(Arguments):
    findings: Annotated[
        list[Item],
        Field(
            min_length=1,
            max_length=MAX_FINDINGS,
            description="At most 8 items. Each is one fact from the results, as one short"
            " sentence that ends with the numbers of its sources, such as [1][3].",
        ),
    ]
    missing: Annotated[
        list[Item],
        Field(
            default_factory=list,
            max_length=MAX_MISSING,
            description="What the user asked for but no result states, one short item each."
            " Can be empty.",
        ),
    ]


class GenerateReport(Tool[ReportArguments]):
    name = "generate_report"
    description = (
        "Writes a report as the answer. Call it only if the user asks for a report, and only"
        " after other tools gave you the facts. You give the facts, the report is written"
        " for you. Use plain text: no formatting, no links. It ends your work."
    )
    arguments = ReportArguments
    max_per_run = 1
    ends_run = True

    async def run(self, arguments: ReportArguments, run: AgentRun, room: int) -> ToolOutcome:
        sources = run.sources.all()
        if not sources:
            raise ToolRefusedError(
                "A report needs facts, and nothing was read yet. Use search_documents first.",
                note="A report was asked for before anything was read, so none was written.",
            )
        findings: list[tuple[str, list[int]]] = []
        for item in arguments.findings:
            # Numbers inside the text are taken out too, so only checked ones are shown.
            text, numbers = split_citations(item, len(sources))
            text = plain(_SPACE_BEFORE_MARK.sub(r"\1", _LIKE_A_CITATION.sub("", text)))
            if numbers and text:
                findings.append((text, numbers))
        dropped = len(arguments.findings) - len(findings)
        if not findings:
            raise ToolRefusedError(
                "No finding ends with the number of a source that a result gave you. Use"
                " only those numbers, such as [1].",
                note="The report named no source that was read, so it was not used.",
            )
        numbers = list(dict.fromkeys(number for _, cited in findings for number in cited))
        # No numbers here at all: a point that no source answers has no source.
        missing = [
            text
            for item in arguments.missing
            if (text := plain(_LIKE_A_CITATION.sub("", split_citations(item, 0)[0])))
        ]
        report = render_report(
            plain(run.question),
            findings,
            missing,
            [sources[number - 1] for number in sorted(numbers)],
            self._limits(run, len(sources), len(numbers), dropped, datetime.now(UTC).date()),
        )
        note = f"Wrote a report with {len(findings)} findings from {len(numbers)} sources."
        if dropped:
            note += f" {dropped} statements without a valid source were left out."
        return ToolOutcome(
            to_json({"report": "written"}),
            ok=True,
            note=note,
            sources=tuple(numbers),
            final=FinalAnswer(report, tuple(numbers)),
        )

    @staticmethod
    def _limits(run: AgentRun, read: int, cited: int, dropped: int, today: date) -> list[str]:
        """What the reader must know to judge the report. Counted by the run, not written
        by the model."""
        limits = [
            f"DocuMind wrote this report on {today.isoformat()}. For this question it read"
            f" {read} sources, and the report cites {cited} of them.",
            "Each finding names its sources, and each number belongs to a source that was"
            " really read. Nobody has checked that a source says what its finding says, so"
            " open the sources for anything important.",
        ]
        if dropped:
            limits.append(
                f"{dropped} statements were left out, because they named no source that was read."
            )
        if run.not_read:
            limits.append(
                f"{run.not_read} passages, web results or parts of a document were found but"
                " not read, because there was no room for them. The report may be incomplete."
            )
        if run.failed_steps:
            limits.append(
                f"{run.failed_steps} steps of this run did not work, so evidence may be missing."
            )
        return limits
