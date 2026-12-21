"""Tests for reading an upload. The service behind the route is a fake."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from tempfile import SpooledTemporaryFile
from typing import Any, BinaryIO
from uuid import UUID, uuid4

import pytest
import starlette.formparsers
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request
from starlette.types import Message

from app.api.dependencies import (
    get_current_user,
    get_document_service,
    get_session,
    get_uploading_user,
)
from app.api.uploads import UploadInterruptedError, UploadTimeoutError, receive_file
from app.main import create_app
from app.models import ContentType, Document, DocumentStatus, User, UserRole
from app.services.documents import DocumentNotFoundError
from tests.files import PDF

URL = "/api/v1/documents"
USER_ID = uuid4()


class FakeService:
    def __init__(self) -> None:
        self.uploads: list[tuple[UUID, str, bytes]] = []
        self.is_new = True
        self.deleted: list[tuple[UUID, UUID]] = []
        self.known: set[UUID] = set()

    async def delete(self, owner_id: UUID, document_id: UUID) -> None:
        if document_id not in self.known:
            raise DocumentNotFoundError("Document not found")
        self.deleted.append((owner_id, document_id))

    async def upload(
        self, owner_id: UUID, raw_filename: str, source: BinaryIO
    ) -> tuple[Document, bool]:
        self.uploads.append((owner_id, raw_filename, source.read()))
        now = datetime.now(UTC)
        document = Document(
            id=uuid4(),
            owner_id=owner_id,
            filename=raw_filename,
            type=ContentType.PDF,
            size_bytes=1,
            file_hash="a" * 64,
            storage_key="internal/key",
            status=DocumentStatus.QUEUED,
            created_at=now,
            updated_at=now,
        )
        return document, self.is_new


@pytest.fixture
def service() -> FakeService:
    return FakeService()


@pytest.fixture
def app(service: FakeService) -> FastAPI:
    app = create_app()
    app.dependency_overrides[get_document_service] = lambda: service
    app.dependency_overrides[get_uploading_user] = lambda: User(id=USER_ID)
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.fixture
def temporary_files(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Any]]:
    """Every temporary file that the form parser creates."""
    created: list[Any] = []

    def create(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401
        created.append(SpooledTemporaryFile(*args, **kwargs))  # noqa: SIM115
        return created[-1]

    monkeypatch.setattr(starlette.formparsers, "SpooledTemporaryFile", create)
    yield created


@pytest.mark.parametrize(("is_new", "status"), [(True, 201), (False, 200)])
async def test_file_reaches_the_service(
    client: AsyncClient,
    service: FakeService,
    temporary_files: list[Any],
    is_new: bool,
    status: int,
) -> None:
    service.is_new = is_new

    response = await client.post(URL, files={"file": ("a.pdf", PDF, "text/html")})

    assert response.status_code == status
    assert service.uploads == [(USER_ID, "a.pdf", PDF)]
    assert response.json().keys() == {
        *("id", "filename", "type", "size_bytes", "status"),
        *("error_message", "created_at", "updated_at"),
    }
    assert [file.closed for file in temporary_files] == [True]


FILE = ("file", ("a.pdf", PDF))


# The exact format of a form. A test can leave parts out.
PART = b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
RAW = {"Content-Type": "multipart/form-data; boundary=b"}


async def test_handwritten_form_is_accepted(client: AsyncClient, service: FakeService) -> None:
    """Proves that the incomplete forms below fail only because something is missing."""
    response = await client.post(URL, content=PART + PDF + b"\r\n--b--\r\n", headers=RAW)

    assert response.status_code == 201
    assert service.uploads == [(USER_ID, "a.pdf", PDF)]


@pytest.mark.parametrize(
    "form",
    [
        {"files": [FILE, FILE]},
        {"files": [FILE, ("other", ("b.pdf", PDF))]},
        {"files": [("wrong", ("a.pdf", PDF))]},
        {"files": [FILE], "data": {"extra": "x"}},
        {"data": {"file": "not a file"}},  # sent in another format
        {"content": PDF},
        {"json": {"file": "x"}},
        {"content": b"x", "headers": {"Content-Type": "multipart/form-data"}},  # no boundary
        {"content": b"x", "headers": RAW},
        {"content": PART + PDF, "headers": RAW},  # cut off within the file
        {"content": PART + PDF + b"\r\n--b\r\n", "headers": RAW},  # cut off after it
        {"content": PART + b"x" * 2_000_000, "headers": RAW},  # the same, already on disk
        {"content": b"--b\r\nX: " + b"x" * 10_000, "headers": RAW},  # a very long header
        {"content": b"--b\r\n" + b"X: y\r\n" * 100, "headers": RAW},  # very many headers
        {},
    ],
)
async def test_anything_but_one_file_is_refused(
    client: AsyncClient, service: FakeService, temporary_files: list[Any], form: dict[str, Any]
) -> None:
    response = await client.post(URL, **form)

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_upload"
    assert service.uploads == []
    assert all(file.closed for file in temporary_files)


async def test_too_large_body_never_reaches_the_service(
    client: AsyncClient, service: FakeService, temporary_files: list[Any]
) -> None:
    async def endless() -> AsyncIterator[bytes]:
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
        while True:
            yield b"x" * 1024 * 1024

    response = await client.post(
        URL, content=endless(), headers={"Content-Type": "multipart/form-data; boundary=b"}
    )

    assert response.status_code == 413
    assert service.uploads == []
    assert [file.closed for file in temporary_files] == [True]


async def test_body_is_not_read_without_a_login(app: FastAPI) -> None:
    del app.dependency_overrides[get_uploading_user]
    app.dependency_overrides[get_session] = lambda: None  # not used without a token
    pieces_read = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal pieces_read
        while True:
            pieces_read += 1
            yield b"x" * 1024

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            URL, content=body(), headers={"Content-Type": "multipart/form-data; boundary=b"}
        )

    assert response.status_code == 401
    assert pieces_read == 0


HEADERS = [(b"content-type", b"multipart/form-data; boundary=b")]
START = b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n%PDF-'


@pytest.mark.parametrize("reason", ["too slow", "client gone", "cancelled"])
async def test_temporary_file_is_removed_if_the_upload_stops(
    temporary_files: list[Any], reason: str
) -> None:
    stuck = asyncio.Event()
    messages: list[Message] = [{"type": "http.request", "body": START, "more_body": True}]
    if reason == "client gone":
        messages.append({"type": "http.disconnect"})

    async def receive() -> Message:
        if not messages:
            stuck.set()
            await asyncio.sleep(60)
        return messages.pop(0)

    async def read() -> None:
        request = Request({"type": "http", "method": "POST", "headers": HEADERS}, receive)
        async with receive_file(request, timeout_seconds=0.1 if reason == "too slow" else 30):
            raise AssertionError("the upload never ended")

    task = asyncio.create_task(read())
    if reason == "cancelled":
        await stuck.wait()
        task.cancel()
    expected = {
        "too slow": UploadTimeoutError,
        "client gone": UploadInterruptedError,
        "cancelled": asyncio.CancelledError,
    }
    with pytest.raises(expected[reason]):
        await task

    assert [file.closed for file in temporary_files] == [True]


async def test_docs_show_the_file_field(client: AsyncClient) -> None:
    schema = (await client.get("/api/v1/openapi.json")).json()

    body = schema["paths"][URL]["post"]["requestBody"]["content"]["multipart/form-data"]
    assert body["schema"]["properties"]["file"]["format"] == "binary"


# --- DELETE /documents/{id}. The service behind the route is a fake here as well. ---


async def test_delete_passes_the_user_of_the_login_and_answers_without_a_body(
    app: FastAPI, client: AsyncClient, service: FakeService
) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID)
    document_id = uuid4()
    service.known.add(document_id)

    response = await client.delete(f"{URL}/{document_id}")

    assert (response.status_code, response.content) == (204, b"")
    # The owner comes from the login, and from nowhere else.
    assert service.deleted == [(USER_ID, document_id)]


async def test_delete_of_an_unknown_document_is_a_404_in_the_usual_form(
    app: FastAPI, client: AsyncClient, service: FakeService
) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID)

    response = await client.delete(f"{URL}/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == {
        "code": "document_not_found",
        "message": "Document not found",
        "request_id": response.headers["X-Request-ID"],
    }
    assert service.deleted == []


async def test_delete_needs_a_login_and_a_real_id(
    app: FastAPI, client: AsyncClient, service: FakeService
) -> None:
    document_id = uuid4()
    service.known.add(document_id)
    app.dependency_overrides[get_session] = lambda: None

    without_login = await client.delete(f"{URL}/{document_id}")
    with_bad_token = await client.delete(
        f"{URL}/{document_id}", headers={"Authorization": "Bearer nonsense"}
    )
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID)
    bad_id = await client.delete(f"{URL}/not-an-id")
    whole_list = await client.delete(URL)

    assert (without_login.status_code, with_bad_token.status_code) == (401, 401)
    assert (bad_id.status_code, bad_id.json()["code"]) == (422, "validation_error")
    assert whole_list.status_code == 405  # there is no "delete everything"
    assert service.deleted == []


async def test_docs_say_what_deleting_means(client: AsyncClient) -> None:
    schema = (await client.get("/api/v1/openapi.json")).json()
    operation = schema["paths"][f"{URL}/{{document_id}}"]

    assert set(operation["delete"]["responses"]) == {
        "204",
        "401",
        "403",
        "404",
        "422",
        "429",
        "503",
    }
    assert "cannot be undone" in operation["delete"]["description"]


# --- a demo account ---


async def test_demo_account_cannot_upload_and_the_file_is_never_looked_at(
    app: FastAPI, client: AsyncClient, service: FakeService
) -> None:
    app.dependency_overrides[get_uploading_user] = lambda: User(id=USER_ID, role=UserRole.DEMO)

    response = await client.post(URL, files={"file": ("a.pdf", PDF, "application/pdf")})

    assert response.status_code == 403
    assert response.json()["code"] == "demo_read_only"
    assert service.uploads == []


async def test_demo_account_cannot_delete(
    app: FastAPI, client: AsyncClient, service: FakeService
) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, role=UserRole.DEMO)
    document_id = uuid4()
    service.known.add(document_id)

    response = await client.delete(f"{URL}/{document_id}")

    assert (response.status_code, response.json()["code"]) == (403, "demo_read_only")
    assert service.deleted == []


@pytest.mark.parametrize("role", [UserRole.USER, UserRole.ADMIN])
async def test_owner_and_normal_users_keep_upload_and_delete(
    app: FastAPI, client: AsyncClient, service: FakeService, role: UserRole
) -> None:
    app.dependency_overrides[get_uploading_user] = lambda: User(id=USER_ID, role=role)
    app.dependency_overrides[get_current_user] = lambda: User(id=USER_ID, role=role)
    document_id = uuid4()
    service.known.add(document_id)

    uploaded = await client.post(URL, files={"file": ("a.pdf", PDF, "application/pdf")})
    deleted = await client.delete(f"{URL}/{document_id}")

    assert (uploaded.status_code, deleted.status_code) == (201, 204)


async def test_docs_name_the_two_routes_that_a_demo_account_cannot_use(
    client: AsyncClient,
) -> None:
    """Only the two that change documents. Listing, opening, previews and videos stay."""
    paths = (await client.get("/api/v1/openapi.json")).json()["paths"]

    refusing = {
        (method, path)
        for path, operations in paths.items()
        if path.startswith(URL)
        for method, operation in operations.items()
        if "403" in operation["responses"]
    }
    assert refusing == {("post", URL), ("delete", f"{URL}/{{document_id}}")}
    assert "demo_read_only" in paths[URL]["post"]["description"]
    assert "demo_read_only" in paths[f"{URL}/{{document_id}}"]["delete"]["description"]
