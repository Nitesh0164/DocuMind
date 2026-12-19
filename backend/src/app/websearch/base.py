"""What a web search service must offer. Tavily now; another one can implement the same."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class WebResult:
    """One page that was found. A stranger wrote all of it, so it is data and never a rule."""

    title: str
    url: str  # always http or https
    text: str = field(repr=False)  # a short excerpt, not the whole page


class WebSearchError(Exception):
    """The search gave no results.

    `counted` is False only if the service has certainly not searched. Then the attempt does
    not use up one of the searches that we may make.
    """

    def __init__(self, *, counted: bool) -> None:
        super().__init__()
        self.counted = counted


class WebSearch(Protocol):
    @property
    def name(self) -> str:
        """The service, for the usage row: "tavily"."""
        ...

    @property
    def model(self) -> str:
        """The kind of search, for the usage row."""
        ...

    async def search(self, query: str) -> list[WebResult]:
        """Return the best results first. Raises WebSearchError.

        One call is one request. It is never repeated, because each request can cost.
        """
        ...
