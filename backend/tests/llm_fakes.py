"""A fake OpenAI server. The real SDK runs, but nothing leaves this machine."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import httpx2
from openai import AsyncOpenAI
from tenacity import wait_none

from app.core.config import OpenAIModel
from app.llm.openai_provider import OpenAIProvider

API_KEY = "sk-fake-key-1234"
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


def error(status: int, code: str | None = None) -> httpx2.Response:
    # Like OpenAI, the message quotes private details.
    message = f"Problem with key {API_KEY} and {PROMPT}"
    return httpx2.Response(status, json={"error": {"message": message, "code": code}})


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
        self.requests.append(json.loads(request.content))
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
