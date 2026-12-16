"""Sends the events of a service to the browser while they are created (SSE)."""

import asyncio
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from typing import TypeVar

from fastapi.sse import format_sse_event
from pydantic import BaseModel
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from app.core.exceptions import AppError, build_error
from app.core.logging import get_logger

logger = get_logger(__name__)

EventT = TypeVar("EventT", bound=BaseModel)


class EventStream(Response):
    """Server-Sent Events: one long answer, made of small messages with a name and JSON.

    The status is sent together with the first event. So a problem before that is a normal
    error answer, such as 429 or 503. After that, the status cannot change any more, and a
    problem becomes an event called "error".

    Starlette's own StreamingResponse starts to watch for a disconnect only when it sends
    the status. Here that begins at once, because most of the waiting happens before.
    """

    media_type = "text/event-stream"

    def __init__(
        self, events: AsyncGenerator[EventT], names: Mapping[type[BaseModel], str]
    ) -> None:
        super().__init__()
        self._events = events
        self._names = names
        del self.headers["content-length"]  # nobody knows the length yet
        self.headers["Cache-Control"] = "no-store"  # the answer is private
        self.headers["X-Accel-Buffering"] = "no"  # proxies must not collect the events

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        work = asyncio.create_task(self._send_events(send))
        leaving = asyncio.create_task(self._wait_until_client_leaves(receive))
        try:
            await asyncio.wait({work, leaving}, return_when=asyncio.FIRST_COMPLETED)
            client_left = not work.done()
        finally:
            # Cancelling `work` also closes the stream of OpenAI. Wait until that is done.
            work.cancel()
            leaving.cancel()
            await asyncio.gather(work, leaving, return_exceptions=True)
        if client_left:
            logger.info("client_left")
        else:
            work.result()  # raises the error of a stream that never started

    @staticmethod
    async def _wait_until_client_leaves(receive: Receive) -> None:
        while (await receive())["type"] != "http.disconnect":
            pass

    async def _send_events(self, send: Send) -> None:
        started = False
        async with aclosing(self._events) as events:
            try:
                async for event in events:
                    if not started:
                        await send(
                            {
                                "type": "http.response.start",
                                "status": self.status_code,
                                "headers": self.raw_headers,
                            }
                        )
                        started = True
                    await self._send(send, self._names[type(event)], event)
            except Exception as error:
                if not started:
                    raise
                if isinstance(error, AppError):
                    body = build_error(error.code, error.message)
                else:
                    logger.exception("unhandled_error")
                    body = build_error(
                        "internal_error", "Something went wrong. Please try again later."
                    )
                await self._send(send, "error", body)
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    @staticmethod
    async def _send(send: Send, name: str, data: BaseModel) -> None:
        body = format_sse_event(event=name, data_str=data.model_dump_json())
        await send({"type": "http.response.body", "body": body, "more_body": True})
