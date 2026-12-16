"""Tests for BodySizeLimitMiddleware, in the order in which the real app uses it."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from starlette.types import Message, Receive, Scope, Send

from app.core.middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    _BodyTooLargeError,
)


class Note(BaseModel):
    text: str


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, default_limit=100, limits_by_path={"/large": 1000})
    app.add_middleware(RequestContextMiddleware)

    @app.post("/large")
    @app.post("/raw")
    async def raw(request: Request) -> int:
        return len(await request.body())

    @app.post("/json")
    async def json_body(note: Note) -> int:
        return len(note.text)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def in_pieces(size: int) -> AsyncIterator[bytes]:
    """A body without a Content-Length header."""
    for _ in range(size // 10):
        yield b"x" * 10
    yield b"x" * (size % 10)


@pytest.mark.parametrize("path", ["/raw", "/large"])
async def test_exact_limit_is_allowed_and_one_byte_more_is_not(
    client: AsyncClient, path: str
) -> None:
    limit = 100 if path == "/raw" else 1000
    for body in (b"x" * limit, in_pieces(limit)):
        assert (await client.post(path, content=body)).json() == limit

    for body in (b"x" * (limit + 1), in_pieces(limit + 1)):
        response = await client.post(path, content=body)
        assert response.status_code == 413
        assert response.json()["code"] == "request_too_large"
        assert response.json()["request_id"] == response.headers["X-Request-ID"]


async def test_json_route_gives_the_same_answer(client: AsyncClient) -> None:
    """FastAPI itself would answer 400 here."""
    response = await client.post(
        "/json", content=in_pieces(500), headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 413
    assert response.json()["code"] == "request_too_large"


async def test_false_small_size_does_not_help(client: AsyncClient) -> None:
    response = await client.post("/raw", content=in_pieces(500), headers={"Content-Length": "5"})

    assert response.status_code == 413


async def test_large_claimed_size_is_refused_before_the_body_is_read(client: AsyncClient) -> None:
    pieces_read = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal pieces_read
        pieces_read += 1
        yield b"x"

    response = await client.post("/raw", content=body(), headers={"Content-Length": "101"})

    assert response.status_code == 413
    assert pieces_read == 0


async def test_connection_is_cut_if_the_answer_has_already_started() -> None:
    sent: list[Message] = []

    async def answers_too_early(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        while (await receive())["more_body"]:
            pass

    async def receive() -> Message:
        return {"type": "http.request", "body": b"x" * 60, "more_body": True}

    async def send(message: Message) -> None:
        sent.append(message)

    app = BodySizeLimitMiddleware(answers_too_early, default_limit=100, limits_by_path={})
    with pytest.raises(_BodyTooLargeError):
        await app({"type": "http", "path": "/", "headers": []}, receive, send)

    assert [message["type"] for message in sent] == ["http.response.start"]


async def test_other_errors_are_passed_on() -> None:
    async def broken(scope: Scope, receive: Receive, send: Send) -> None:
        raise ValueError("a bug")

    async def never(*args: object) -> Message:
        raise AssertionError

    app = BodySizeLimitMiddleware(broken, default_limit=100, limits_by_path={})
    with pytest.raises(ValueError, match="a bug"):
        await app({"type": "http", "path": "/", "headers": []}, never, never)  # type: ignore[arg-type]
