"""Tests for the Tavily client, with a fake server. No test reaches the real service."""

import json
from typing import Any

import httpx
import pytest
from pydantic import HttpUrl, SecretStr

from app.websearch.base import WebResult, WebSearch, WebSearchError
from app.websearch.tavily import (
    CUT_MARK,
    MAX_TEXT_CHARACTERS,
    TavilySearch,
    create_tavily_client,
)
from tests.conftest import ReadLogs

KEY = "tvly-fake-key-1234"
QUERY = "notice period law"
Reply = httpx.Response | Exception


def found(url: str = "https://example.org/a", title: str = "A page", content: str = "Text.") -> Any:  # noqa: ANN401
    return {"title": title, "url": url, "content": content, "score": 0.9, "raw_content": None}


def answer(*results: Any) -> httpx.Response:  # noqa: ANN401
    body = {"query": QUERY, "results": list(results), "usage": {"credits": 1}}
    return httpx.Response(200, json=body)


class FakeTavily:
    def __init__(self, reply: Reply) -> None:
        self._reply = reply
        self.requests: list[httpx.Request] = []
        self.client = httpx.AsyncClient(
            base_url="https://tavily.test", transport=httpx.MockTransport(self._handle)
        )

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self._reply, Exception):
            raise self._reply
        return self._reply

    def search(self) -> TavilySearch:
        return TavilySearch(self.client, SecretStr(KEY))


async def test_one_cheap_search_is_asked_for_and_nothing_that_costs_more() -> None:
    tavily = FakeTavily(answer(found()))
    search: WebSearch = tavily.search()  # it fits the interface

    results = await search.search(QUERY)

    [request] = tavily.requests
    assert (request.method, str(request.url)) == ("POST", "https://tavily.test/search")
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "query": QUERY,
        "search_depth": "basic",
        "auto_parameters": False,
        "max_results": 3,
        "chunks_per_source": 2,
        "topic": "general",
        "include_answer": False,
        "include_raw_content": False,
        "include_images": False,
        "include_usage": True,
    }
    assert results == [WebResult("A page", "https://example.org/a", "Text.")]
    assert (search.name, search.model) == ("tavily", "search-basic")


async def test_texts_become_one_clean_line_and_a_long_one_is_cut_with_a_mark() -> None:
    long_text = "word " * 400
    tavily = FakeTavily(
        answer(
            found(title="  A\n\ttitle\x00 ", content="First\nline.\r\n\x07Second."),
            found("https://example.org/b", content=long_text),
        )
    )

    first, second = await tavily.search().search(QUERY)

    assert (first.title, first.text) == ("A title", "First line. Second.")
    assert second.text.endswith("word" + CUT_MARK)
    assert len(second.text) <= MAX_TEXT_CHARACTERS + len(CUT_MARK)


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "file:///etc/passwd",
        "ftp://example.org/a",
        "https://bank.example@evil.test/login",  # looks like another site
        "https://",  # no host
        "/relative/path",
        "https://example.org/a b",
        "https://example.org/" + "a" * 2000,
        "http://[broken",
    ],
)
async def test_result_without_a_normal_web_address_is_left_out(url: str) -> None:
    tavily = FakeTavily(answer(found(url), found("http://example.org/ok")))

    results = await tavily.search().search(QUERY)

    assert [result.url for result in results] == ["http://example.org/ok"]


async def test_at_most_three_results_and_none_without_text() -> None:
    pages = [found(f"https://example.org/{number}") for number in range(5)]
    pages[1]["content"] = "  "
    tavily = FakeTavily(answer(*pages))

    results = await tavily.search().search(QUERY)

    assert [result.url[-1] for result in results] == ["0", "2"]


@pytest.mark.parametrize(
    ("reply", "counted"),
    [
        (httpx.Response(401, json={"detail": {"error": "Unauthorized"}}), False),  # wrong key
        (httpx.Response(400, json={}), False),
        (httpx.Response(429, json={}), False),  # too many requests
        (httpx.Response(432, json={}), False),  # the limit of our plan
        (httpx.Response(302, headers={"Location": "https://evil.test/"}), False),
        (httpx.ConnectError("refused"), False),  # nothing was sent
        (httpx.Response(500, text="oops"), True),  # it may have searched
        (httpx.ReadTimeout("slow"), True),
        (httpx.Response(200, text="not json"), True),
        (httpx.Response(200, json={"results": "none"}), True),
        (httpx.Response(200, content=b" " * 200_001), True),
    ],
)
async def test_failed_search_says_if_it_may_have_been_counted(reply: Reply, counted: bool) -> None:
    tavily = FakeTavily(reply)

    with pytest.raises(WebSearchError) as failed:
        await tavily.search().search(QUERY)

    assert failed.value.counted is counted
    assert len(tavily.requests) == 1  # never repeated, and no redirect is followed


@pytest.mark.parametrize(
    "reply",
    [answer(found()), httpx.Response(500, text=f"failed for {QUERY}"), httpx.ReadTimeout("slow")],
)
async def test_logs_and_errors_hold_no_key_and_no_query(reply: Reply, read_logs: ReadLogs) -> None:
    tavily = FakeTavily(reply)

    try:
        await tavily.search().search(QUERY)
    except WebSearchError as error:
        # The original error holds the request, and the request holds the key.
        assert error.__cause__ is None
        assert error.__context__ is None or error.__suppress_context__
        assert str(error) == ""

    logs = str(read_logs())
    assert "web_search" in logs
    assert KEY not in logs
    assert QUERY not in logs
    assert KEY not in repr(tavily.search().__dict__)


async def test_client_follows_no_redirect_and_has_a_time_limit() -> None:
    client = create_tavily_client(HttpUrl("https://api.tavily.com"))

    assert client.follow_redirects is False
    assert client.timeout == httpx.Timeout(10.0)
    assert str(client.base_url) == "https://api.tavily.com/"
    await client.aclose()
