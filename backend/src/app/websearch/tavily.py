"""Asks Tavily, a search service for AI applications. Docs: https://docs.tavily.com

The key and the query go only to the address in the settings. We never open a page that was
found, and we follow no redirect. So a result cannot make our server call another address.
"""

import asyncio
import re
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, HttpUrl, SecretStr, ValidationError

from app.core.logging import get_logger
from app.websearch.base import WebResult, WebSearchError

logger = get_logger(__name__)

MAX_RESULTS = 3
TIMEOUT_SECONDS = 10.0  # for the whole request
MAX_TEXT_CHARACTERS = 1200
MAX_TITLE_CHARACTERS = 200
MAX_URL_CHARACTERS = 2000
# Tavily writes this between excerpts of a page. We add it where we cut a text, so that
# nobody takes a cut text for a complete one.
CUT_MARK = " [...]"
_MAX_RESPONSE_BYTES = 200_000
_CONTROL = re.compile("[\x00-\x1f\x7f\ud800-\udfff]")


class _Found(BaseModel):
    title: str = ""
    url: str
    content: str = ""


class _Usage(BaseModel):
    credits: float | None = None


class _Answer(BaseModel):
    results: list[_Found]
    usage: _Usage | None = None


def create_tavily_client(url: HttpUrl) -> httpx.AsyncClient:
    """The caller must close it when the app stops."""
    return httpx.AsyncClient(base_url=str(url), timeout=TIMEOUT_SECONDS, follow_redirects=False)


def _clean(text: str, limit: int) -> str:
    """One line without control characters. A text that is too long is cut and marked."""
    text = _CONTROL.sub("", " ".join(text.split()))
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + CUT_MARK


def _safe_url(url: str) -> str | None:
    """Only a normal web address may be shown as a link."""
    if len(url) > MAX_URL_CHARACTERS or _CONTROL.search(url) or " " in url:
        return None
    try:
        parts = urlsplit(url)
        named = bool(parts.hostname)
    except ValueError:
        return None
    # Not javascript: or file:, and no "user@" that makes an address look like another one.
    if parts.scheme not in ("http", "https") or not named or parts.username or parts.password:
        return None
    return url


class TavilySearch:
    name = "tavily"
    model = "search-basic"

    def __init__(self, client: httpx.AsyncClient, api_key: SecretStr) -> None:
        self._client = client
        self._api_key = api_key

    async def search(self, query: str) -> list[WebResult]:
        body = {
            "query": query,
            "search_depth": "basic",  # 1 credit. "advanced" costs 2
            "auto_parameters": False,  # true costs 2 credits, and may choose "advanced"
            "max_results": MAX_RESULTS,
            "chunks_per_source": 2,  # excerpts per page, each about 500 characters
            "topic": "general",
            # Nothing that makes the answer longer: no text written by a model, no whole
            # pages and no images.
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
            "include_usage": True,  # says how many credits this search cost
        }
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                response = await self._client.post("/search", json=body, headers=headers)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            # No connection, so nothing was sent.
            logger.warning("web_search_failed", error_type=type(error).__name__)
            raise WebSearchError(counted=False) from None
        except (httpx.HTTPError, TimeoutError) as error:
            # "from None": the original error holds the request, and with it the key.
            logger.warning("web_search_failed", error_type=type(error).__name__)
            raise WebSearchError(counted=True) from None

        if response.status_code != httpx.codes.OK:
            # Never the body: it can repeat the query. 4xx means that Tavily refused the
            # request before it searched: a wrong key, or a limit of our plan.
            logger.warning("web_search_failed", status=response.status_code)
            raise WebSearchError(counted=response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR)
        if len(response.content) > _MAX_RESPONSE_BYTES:
            logger.warning("web_search_failed", error_type="answer too large")
            raise WebSearchError(counted=True)
        try:
            answer = _Answer.model_validate_json(response.content)
        except ValidationError:
            logger.warning("web_search_failed", error_type="answer not understood")
            raise WebSearchError(counted=True) from None

        results: list[WebResult] = []
        for found in answer.results[:MAX_RESULTS]:
            url = _safe_url(found.url)
            text = _clean(found.content, MAX_TEXT_CHARACTERS)
            if url is None or not text:
                logger.warning("web_result_left_out", reason="url" if url is None else "empty")
                continue
            results.append(WebResult(_clean(found.title, MAX_TITLE_CHARACTERS), url, text))
        logger.info(
            "web_search_answered",
            results=len(results),
            credits=answer.usage.credits if answer.usage else None,
        )
        return results
