"""A fake OpenAI server. The real SDK runs, but nothing leaves this machine."""

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx2
from openai import AsyncOpenAI
from tenacity import wait_none

from app.core.config import OpenAIModel
from app.llm.base import ToolSpec
from app.llm.openai_embeddings import DIMENSIONS, OpenAIEmbeddings
from app.llm.openai_provider import OpenAIProvider
from app.llm.openai_transcription import OpenAITranscription

API_KEY = "sk-fake-key-1234"
# A tool as the agent will offer it. Nothing in these tests runs it.
SEARCH_TOOL = ToolSpec(
    name="search_documents",
    description="Find passages in the documents of the user.",
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    },
)
PROMPT = "private prompt text"
ANSWER = "private answer text"

Reply = httpx2.Response | Exception


def answer(**changes: object) -> httpx2.Response:
    """A successful reply in OpenAI's format. 2000 input tokens, partly cached."""
    body: dict[str, Any] = {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1,
        "model": "gpt-6-luna",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {"role": "assistant", "content": ANSWER},
            }
        ],
        "usage": {
            "prompt_tokens": 2000,
            "completion_tokens": 100,
            "total_tokens": 2100,
            "prompt_tokens_details": {"cached_tokens": 1000, "cache_write_tokens": 400},
        },
    }
    return httpx2.Response(200, json=body | changes)


def tool_call_answer(*calls: tuple[str, str], kind: str = "function") -> httpx2.Response:
    """The model asks for tools instead of answering. Each call is (name, arguments).

    The tokens are the ones of answer(). The IDs are call_1, call_2 and so on.
    """
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": f"call_{number}", "type": kind, kind: {"name": name, "arguments": arguments}}
            for number, (name, arguments) in enumerate(calls, start=1)
        ],
    }
    return answer(choices=[{"index": 0, "finish_reason": "tool_calls", "message": message}])


def error(status: int, code: str | None = None) -> httpx2.Response:
    # Like OpenAI, the message quotes private details.
    message = f"Problem with key {API_KEY} and {PROMPT}"
    return httpx2.Response(status, json={"error": {"message": message, "code": code}})


class StreamedAnswer(httpx2.AsyncByteStream):
    """A streamed reply. Use .response() as a reply of FakeOpenAI.

    2000 input and 100 output tokens, like answer().
    """

    def __init__(
        self,
        *pieces: str,
        finish_reason: str | None = "stop",
        usage: bool = True,
        problem: Exception | None = None,
        pause_after: int | None = None,
    ) -> None:
        self._pieces = pieces
        self._finish_reason = finish_reason
        self._usage = usage
        self._problem = problem  # raised after the pieces
        self._pause_after = pause_after  # wait forever after this many pieces
        self.paused = asyncio.Event()
        self.closed = False

    def response(self) -> httpx2.Response:
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, stream=self)

    @staticmethod
    def _event(**changes: object) -> bytes:
        body: dict[str, Any] = {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "gpt-6-luna",
            "choices": [],
        }
        return f"data: {json.dumps(body | changes)}\n\n".encode()

    def _choice(self, delta: dict[str, str], finish_reason: str | None = None) -> bytes:
        return self._event(choices=[{"index": 0, "delta": delta, "finish_reason": finish_reason}])

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._choice({"role": "assistant", "content": ""})
        for number, piece in enumerate(self._pieces):
            if number == self._pause_after:
                self.paused.set()
                await asyncio.Event().wait()
            yield self._choice({"content": piece})
        if self._problem:
            raise self._problem
        if self._finish_reason:
            yield self._choice({}, self._finish_reason)
        if self._usage:
            yield self._event(usage=json.loads(answer().content)["usage"])
        yield b"data: [DONE]\n\n"

    async def aclose(self) -> None:
        self.closed = True


class FakeOpenAI:
    """Gives the prepared replies in order and remembers the requests."""

    def __init__(self, *replies: Reply | Callable[[], Reply]) -> None:
        self._replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.arrived = asyncio.Semaphore(0)  # acquire() waits for the next request
        self.may_answer = asyncio.Event()  # clear it to keep calls waiting
        self.may_answer.set()
        self.client = AsyncOpenAI(
            api_key=API_KEY,
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle)),
        )

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        # A GET, such as the list of models, has no body.
        self.requests.append(json.loads(request.content) if request.content else {})
        self.arrived.release()
        await self.may_answer.wait()
        reply = self._replies.pop(0)
        if callable(reply):
            reply = reply()
        if isinstance(reply, Exception):
            raise reply
        return reply

    def provider(self, model: OpenAIModel = "gpt-6-luna") -> OpenAIProvider:
        return OpenAIProvider(self.client, model, wait=wait_none())


def spoken(text: str, seconds: float | None = 30) -> httpx2.Response:
    """A transcription in OpenAI's format."""
    usage = None if seconds is None else {"type": "duration", "seconds": seconds}
    return httpx2.Response(200, json={"text": text, "languages": [], "usage": usage})


class FakeSpeech(FakeOpenAI):
    """Answers requests for transcriptions. Remembers the sound files instead of JSON."""

    def __init__(self, *replies: Reply | Callable[[], Reply]) -> None:
        super().__init__(*replies)
        self.sounds: list[bytes] = []

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        assert b"gpt-transcribe" in body
        self.sounds.append(body[body.index(b"RIFF") :])
        # The rest is the same, but it expects JSON.
        return await super()._handle(httpx2.Request("POST", request.url, json={}))

    def transcription(self) -> OpenAITranscription:
        return OpenAITranscription(self.client, wait=wait_none())


def fake_vector(tokens: list[int]) -> list[float]:
    """Equal texts get equal vectors, different ones almost always different."""
    digest = hashlib.sha256(json.dumps(tokens).encode()).digest()
    vector = [0.0] * DIMENSIONS
    for place in range(8):
        vector[int.from_bytes(digest[place * 2 : place * 2 + 2], "big") % DIMENSIONS] = 0.5
    return vector


class FakeEmbeddings(FakeOpenAI):
    """Answers every request for embeddings. Put problems into `problems` to fail first."""

    def __init__(self, *problems: Reply) -> None:
        super().__init__()
        self.problems = list(problems)
        self.bought: list[list[int]] = []  # every text that was answered

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        self.arrived.release()
        await self.may_answer.wait()
        if self.problems:
            problem = self.problems.pop(0)
            if isinstance(problem, Exception):
                raise problem
            return problem
        texts: list[list[int]] = body["input"]
        self.bought += texts
        return httpx2.Response(200, json=embedding_answer(texts))

    def embeddings(self) -> OpenAIEmbeddings:
        return OpenAIEmbeddings(self.client, wait=wait_none())


def embedding_answer(texts: list[list[int]]) -> dict[str, Any]:
    tokens = sum(len(text) for text in texts)
    return {
        "object": "list",
        "model": "text-embedding-3-small",
        "data": [
            {"object": "embedding", "index": index, "embedding": fake_vector(text)}
            for index, text in enumerate(texts)
        ],
        "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
    }
