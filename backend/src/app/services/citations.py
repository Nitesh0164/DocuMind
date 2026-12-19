"""Lets only cited text of an answer through, while the answer is still being written."""

import re

from app.core.logging import get_logger

logger = get_logger(__name__)

# The model writes exactly this if the passages do not contain the answer.
NO_ANSWER = "NO_ANSWER"
_CITATION = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\]")  # [1] or [1, 3]


class CitationFilter:
    """Holds text back until a valid citation follows it.

    So the user never sees a claim that no passage was named for. Numbers of passages that
    do not exist are removed. It cannot check if the passage really says so.
    """

    def __init__(self, passages: int) -> None:
        self._passages = passages
        self._held = ""
        self.cited: list[int] = []  # each number once, in the order of the answer
        # True after finish() if text at the end was taken out of an answer that has cited
        # text as well. The user is told, because the answer may be incomplete now.
        self.dropped = False

    def feed(self, piece: str) -> str:
        """Add a piece of the answer. Returns the text that may be shown now."""
        self._held += piece
        if not self.cited and self._held.lstrip().startswith(NO_ANSWER):
            return ""
        shown = ""  # what is certain
        pending = ""  # what still needs a citation
        position = 0
        shown_until = 0
        for match in _CITATION.finditer(self._held):
            pending += self._held[position : match.start()]
            position = match.end()
            numbers = [int(number) for number in match[1].split(",")]
            valid = [number for number in numbers if 1 <= number <= self._passages]
            if not valid:
                pending = pending.rstrip(" \t")
                continue
            shown += pending + "".join(f"[{number}]" for number in valid)
            pending = ""
            shown_until = position
            self.cited += [number for number in dict.fromkeys(valid) if number not in self.cited]
        self._held = self._held[shown_until:]
        return shown

    def finish(self) -> str:
        """Call this at the end. Returns a last full stop, but no text without a citation."""
        rest = _CITATION.sub("", self._held).rstrip()
        self._held = ""
        if not self.cited:
            return ""
        if any(character.isalnum() for character in rest):
            logger.warning("uncited_text_dropped", characters=len(rest))
            self.dropped = True
            return ""
        return rest


def split_citations(text: str, sources: int) -> tuple[str, list[int]]:
    """Take every citation out of a text. Return the rest, and the numbers that are valid.

    Valid is a number from 1 to `sources`. Each is returned once, in the order of the text.
    """
    numbers = [int(number) for match in _CITATION.finditer(text) for number in match[1].split(",")]
    valid = [number for number in dict.fromkeys(numbers) if 1 <= number <= sources]
    return _CITATION.sub("", text), valid
