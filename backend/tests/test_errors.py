"""Tests for request IDs, request logging and error responses."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, Field
from structlog.contextvars import get_contextvars

from app.core.exceptions import AppError
from app.main import create_app
from tests.conftest import ReadLogs


class TeapotError(AppError):
    status_code = 418
    code = "teapot"


class Login(BaseModel):
    password: str = Field(max_length=5)


def add_test_routes(app: FastAPI) -> None:
    """Routes that misbehave on purpose. They exist only in these tests."""

    @app.get("/teapot")
    async def teapot() -> None:
        raise TeapotError("I cannot brew coffee")

    @app.get("/crash")
    async def crash() -> None:
        raise RuntimeError("secret database detail")

    @app.post("/login")
    async def login(body: Login) -> None: ...

    @app.get("/whoami")
    async def whoami() -> str:
        await asyncio.sleep(0.01)  # lets other requests run in between
        return str(get_contextvars()["request_id"])

    @app.get("/broken-stream")
    async def broken_stream() -> StreamingResponse:
        async def chunks() -> AsyncIterator[str]:
            yield "first"
            raise RuntimeError("broke halfway")

        return StreamingResponse(chunks())


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = create_app()
    add_test_routes(app)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_request_id_is_created_and_matches_the_error_body(client: AsyncClient) -> None:
    response = await client.get("/missing")

    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32
    assert response.json() == {
        "code": "not_found",
        "message": "Not Found",
        "request_id": request_id,
    }


async def test_valid_request_id_from_the_caller_is_kept(client: AsyncClient) -> None:
    response = await client.get("/whoami", headers={"X-Request-ID": "my-test-1"})

    assert response.headers["X-Request-ID"] == "my-test-1"
    assert response.json() == "my-test-1"


@pytest.mark.parametrize("bad_id", ["", "a" * 65, "has space", 'quote"', "<script>", "abc\t"])
async def test_unsafe_request_id_is_replaced(client: AsyncClient, bad_id: str) -> None:
    response = await client.get("/whoami", headers={"X-Request-ID": bad_id})

    assert response.headers["X-Request-ID"] != bad_id
    assert len(response.headers["X-Request-ID"]) == 32


async def test_simultaneous_requests_do_not_mix_ids(client: AsyncClient) -> None:
    ids = [f"request-{number}" for number in range(20)]

    responses = await asyncio.gather(
        *(client.get("/whoami", headers={"X-Request-ID": request_id}) for request_id in ids)
    )

    assert [response.json() for response in responses] == ids


async def test_app_error_uses_its_own_status_and_code(client: AsyncClient) -> None:
    response = await client.get("/teapot")

    assert response.status_code == 418
    assert response.json()["code"] == "teapot"
    assert response.json()["message"] == "I cannot brew coffee"


async def test_wrong_method_still_lists_the_allowed_ones(client: AsyncClient) -> None:
    response = await client.post("/teapot")

    assert response.status_code == 405
    assert response.json()["code"] == "method_not_allowed"
    assert response.headers["Allow"] == "GET"


async def test_validation_error_names_the_field_but_not_the_value(client: AsyncClient) -> None:
    response = await client.post("/login", json={"password": "hunter2"})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert "body.password" in response.json()["message"]
    assert "hunter2" not in response.text


async def test_crash_hides_details_from_the_user_but_logs_them_once(
    client: AsyncClient, read_logs: ReadLogs
) -> None:
    response = await client.get("/crash", headers={"X-Request-ID": "crash-1"})

    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "crash-1"
    assert response.json()["code"] == "internal_error"
    assert response.json()["request_id"] == "crash-1"
    assert "secret" not in response.text

    [crash] = [line for line in read_logs() if "exception" in line]
    assert "secret database detail" in crash["exception"]
    assert crash["request_id"] == "crash-1"


async def test_request_is_logged_without_its_query_string(
    client: AsyncClient, read_logs: ReadLogs
) -> None:
    await client.get("/missing?token=hunter2", headers={"X-Request-ID": "log-1"})

    [line] = [line for line in read_logs() if line["event"] == "request_finished"]
    assert line["method"] == "GET"
    assert line["path"] == "/missing"
    assert line["status"] == 404
    assert line["duration_ms"] >= 0
    assert line["request_id"] == "log-1"
    assert "hunter2" not in str(line)


async def test_crash_in_the_middle_of_a_stream_is_not_hidden(client: AsyncClient) -> None:
    with pytest.raises(RuntimeError, match="broke halfway"):
        await client.get("/broken-stream")
