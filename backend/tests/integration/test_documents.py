"""Uploads from the HTTP request to the database and the disk."""

import asyncio
import hashlib
import tempfile
import time
from collections.abc import AsyncIterator, Callable
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.pool import AsyncAdaptedQueuePool

from app.api.dependencies import get_document_service
from app.core.config import get_settings
from app.main import create_app
from app.models import ContentType, Document, DocumentStatus, User
from app.repositories.document import DocumentRepository
from app.services import documents, file_validation
from app.services.documents import DocumentService
from app.services.file_validation import check_video
from app.services.job_queue import JobQueue
from app.storage.base import StorageError, thumbnail_key
from app.storage.local import LocalStorage
from tests.conftest import ReadLogs
from tests.files import JPEG, MP4, PDF, PNG, all_files
from tests.integration.conftest import Sessions
from tests.integration.videos import make_video

pytestmark = pytest.mark.integration

URL = "/api/v1/documents"
PASSWORD = "correct horse battery"  # noqa: S105
Headers = dict[str, str]


@pytest.fixture
def upload_dir(tmp_path: Path) -> Path:
    return tmp_path / "uploads"


@pytest.fixture(autouse=True)
def temp_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where temporary files go. Every test can check that it is empty at the end."""
    folder = tmp_path / "temp"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


@pytest.fixture
def storage(upload_dir: Path) -> LocalStorage:
    return LocalStorage(upload_dir)


class FakeQueue(JobQueue):
    """Remembers which documents were queued. test_job_queue.py uses the real Redis."""

    def __init__(self) -> None:
        self.queued: list[UUID] = []

    async def ingest(self, owner_id: UUID, document_id: UUID) -> None:
        self.queued.append(document_id)


@pytest.fixture
def queue() -> FakeQueue:
    return FakeQueue()


@pytest.fixture
def service(sessions: Sessions, storage: LocalStorage, queue: JobQueue) -> DocumentService:
    settings = get_settings().model_copy(update={"max_upload_mb": 1})
    return DocumentService(sessions, storage, queue, settings)


@pytest.fixture
def api(
    engine: AsyncEngine, sessions: Sessions, storage: LocalStorage, service: DocumentService
) -> FastAPI:
    api = create_app()
    api.state.engine, api.state.session_factory = engine, sessions
    api.state.storage = storage
    api.dependency_overrides[get_document_service] = lambda: service
    return api


@pytest.fixture
async def client(api: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=api, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def login(client: AsyncClient, email: str) -> Headers:
    account = {"email": email, "password": PASSWORD}
    new_account = account | {"full_name": "Anna Muster"}
    assert (await client.post("/api/v1/auth/register", json=new_account)).status_code == 201
    tokens = (await client.post("/api/v1/auth/login", json=account)).json()
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture
async def alice(client: AsyncClient) -> Headers:
    return await login(client, "alice@example.com")


@pytest.fixture
async def bob(client: AsyncClient) -> Headers:
    return await login(client, "bob@example.com")


@pytest.fixture
async def user_id(alice: Headers, sessions: Sessions) -> UUID:
    async with sessions() as session:
        user_id: UUID = (await session.scalars(select(User.id))).one()
    return user_id


async def upload(
    client: AsyncClient, headers: Headers, content: bytes = PDF, name: str = "a.pdf"
) -> Response:
    return await client.post(URL, files={"file": (name, content)}, headers=headers)


async def read_rows(sessions: Sessions) -> list[Document]:
    async with sessions() as session:
        return list(await session.scalars(select(Document)))


async def assert_nothing_remains(sessions: Sessions, upload_dir: Path, temp_dir: Path) -> None:
    assert await read_rows(sessions) == []
    assert all_files(upload_dir) == []
    assert all_files(temp_dir) == []


# --- The normal case ---


async def test_upload_is_stored_and_can_be_followed(
    client: AsyncClient,
    alice: Headers,
    user_id: UUID,
    sessions: Sessions,
    upload_dir: Path,
    temp_dir: Path,
    read_logs: ReadLogs,
) -> None:
    response = await upload(client, alice, name="../../My report.pdf")

    assert response.status_code == 201
    created = response.json()
    assert (created["filename"], created["type"]) == ("My report.pdf", "pdf")
    assert (created["size_bytes"], created["status"]) == (len(PDF), "queued")
    assert (await client.get(f"{URL}/{created['id']}", headers=alice)).json() == created
    assert (await client.get(URL, headers=alice)).json() == {"items": [created]}

    (row,) = await read_rows(sessions)
    assert row.file_hash == hashlib.sha256(PDF).hexdigest()
    assert row.storage_key == f"{user_id}/{row.id}"
    (stored,) = all_files(upload_dir)
    assert stored == upload_dir / str(user_id) / str(row.id)
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == row.file_hash
    assert all_files(temp_dir) == []
    assert "document_uploaded" in str(read_logs())
    assert "report" not in str(read_logs())  # file names can be private


async def test_every_supported_type_is_accepted(
    client: AsyncClient, alice: Headers, tmp_path: Path
) -> None:
    video = make_video(tmp_path / "v.mp4", 2).read_bytes()
    for content, name, kind in [
        (PNG, "a.png", "image"),
        (JPEG, "a.jpeg", "image"),
        (video, "a.mp4", "video"),
    ]:
        response = await upload(client, alice, content, name)
        assert (response.status_code, response.json().get("type")) == (201, kind)

    listed = (await client.get(URL, headers=alice)).json()["items"]
    assert [item["filename"] for item in listed] == ["a.mp4", "a.jpeg", "a.png"]  # newest first


async def test_same_file_again_returns_the_first_document(
    client: AsyncClient, alice: Headers, upload_dir: Path, temp_dir: Path
) -> None:
    first = await upload(client, alice)
    second = await upload(client, alice, name="other name.pdf")

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json() == first.json()
    assert len(all_files(upload_dir)) == 1
    assert all_files(temp_dir) == []


# --- Processing ---


async def test_only_new_files_are_queued(
    client: AsyncClient, alice: Headers, queue: FakeQueue, tmp_path: Path
) -> None:
    pdf = (await upload(client, alice)).json()["id"]
    await upload(client, alice)  # the same again
    image = (await upload(client, alice, PNG, "a.png")).json()["id"]
    film = make_video(tmp_path / "a.mp4", 1).read_bytes()
    video = (await upload(client, alice, film, "a.mp4")).json()["id"]

    assert queue.queued == [UUID(pdf), UUID(image), UUID(video)]


async def set_failed(sessions: Sessions) -> None:
    async with sessions() as session:
        await session.execute(
            update(Document).values(status="failed", attempts=3, error_message="Too bad")
        )
        await session.commit()


async def test_uploading_a_failed_document_again_restarts_it(
    client: AsyncClient, alice: Headers, sessions: Sessions, queue: FakeQueue, upload_dir: Path
) -> None:
    document_id = (await upload(client, alice)).json()["id"]
    await set_failed(sessions)
    shown = (await client.get(f"{URL}/{document_id}", headers=alice)).json()
    assert (shown["status"], shown["error_message"]) == ("failed", "Too bad")

    again = await upload(client, alice, name="new name.pdf")

    assert again.status_code == 200
    assert again.json()["id"] == document_id
    assert (again.json()["status"], again.json()["error_message"]) == ("queued", None)
    assert queue.queued == [UUID(document_id)] * 2
    (row,) = await read_rows(sessions)
    assert row.attempts == 0
    assert len(all_files(upload_dir)) == 1


async def test_failed_document_of_another_user_is_not_restarted(
    client: AsyncClient, alice: Headers, bob: Headers, sessions: Sessions, queue: FakeQueue
) -> None:
    mine = (await upload(client, alice)).json()["id"]
    await set_failed(sessions)

    other = await upload(client, bob)

    assert other.status_code == 201
    assert (await client.get(f"{URL}/{mine}", headers=alice)).json()["status"] == "failed"
    assert queue.queued == [UUID(mine), UUID(other.json()["id"])]


async def test_restart_at_the_same_moment_is_queued_once(
    client: AsyncClient, alice: Headers, sessions: Sessions, queue: FakeQueue
) -> None:
    await upload(client, alice)
    await set_failed(sessions)
    queue.queued.clear()

    responses = await asyncio.gather(*[upload(client, alice) for _ in range(5)])

    assert {response.status_code for response in responses} == {200}
    assert len(queue.queued) == 1


async def test_lost_file_is_stored_again(
    client: AsyncClient, alice: Headers, sessions: Sessions, upload_dir: Path
) -> None:
    await upload(client, alice)
    (stored,) = all_files(upload_dir)
    stored.unlink()
    await set_failed(sessions)

    await upload(client, alice)

    assert stored.read_bytes() == PDF


# --- Users are kept apart ---


async def test_users_never_see_documents_of_others(
    client: AsyncClient, alice: Headers, bob: Headers, sessions: Sessions, upload_dir: Path
) -> None:
    mine = (await upload(client, alice)).json()
    response = await upload(client, bob)  # the same file

    # 201, not 200: Bob must not learn that somebody else has this file.
    assert response.status_code == 201
    assert response.json()["id"] != mine["id"]
    assert len(all_files(upload_dir)) == 2

    assert [d["id"] for d in (await client.get(URL, headers=alice)).json()["items"]] == [mine["id"]]
    async with sessions() as session:  # an admin gets no special access here
        await session.execute(
            update(User).where(User.email == "bob@example.com").values(role="admin")
        )
        await session.commit()
    foreign = await client.get(f"{URL}/{mine['id']}", headers=bob)
    missing = await client.get(f"{URL}/{uuid4()}", headers=bob)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json().keys() == missing.json().keys()
    for field in ("code", "message"):
        assert foreign.json()[field] == missing.json()[field]


async def test_thumbnail_is_only_for_its_owner(
    client: AsyncClient,
    alice: Headers,
    bob: Headers,
    storage: LocalStorage,
    sessions: Sessions,
    tmp_path: Path,
) -> None:
    image = (await upload(client, alice, PNG, "a.png")).json()["id"]
    url = f"{URL}/{image}/thumbnail"
    early = await client.get(url, headers=alice)
    assert (early.status_code, early.json()["code"]) == (404, "thumbnail_not_found")

    [row] = await read_rows(sessions)
    small_copy = tmp_path / "small.jpg"
    small_copy.write_bytes(JPEG)
    await storage.save(thumbnail_key(row.storage_key), small_copy)

    mine = await client.get(url, headers=alice)
    assert (mine.status_code, mine.content) == (200, JPEG)
    assert mine.headers["content-type"] == "image/jpeg"
    assert mine.headers["x-content-type-options"] == "nosniff"
    assert mine.headers["cache-control"] == "private, no-store"

    foreign = await client.get(url, headers=bob)
    missing = await client.get(f"{URL}/{uuid4()}/thumbnail", headers=bob)
    for answer in (foreign, missing):
        assert (answer.status_code, answer.json()["code"]) == (404, "document_not_found")
    assert foreign.json()["message"] == missing.json()["message"]


async def test_video_is_only_for_its_owner_and_only_if_it_is_ready(
    client: AsyncClient, alice: Headers, bob: Headers, sessions: Sessions, tmp_path: Path
) -> None:
    film = make_video(tmp_path / "a.mp4", 1).read_bytes()
    video = (await upload(client, alice, film, "a.mp4")).json()["id"]
    pdf = (await upload(client, alice)).json()["id"]
    url = f"{URL}/{video}/video"
    early = await client.get(url, headers=alice)
    async with sessions() as session:
        await session.execute(update(Document).values(status="ready", claim_id=uuid4()))
        await session.commit()
    no_video = await client.get(f"{URL}/{pdf}/video", headers=alice)
    for answer in (early, no_video):
        assert (answer.status_code, answer.json()["code"]) == (404, "video_not_found")

    mine = await client.get(url, headers=alice)
    assert (mine.status_code, mine.content) == (200, film)
    assert mine.headers["content-type"] == "video/mp4"
    assert mine.headers["x-content-type-options"] == "nosniff"
    assert mine.headers["cache-control"] == "private, no-store"

    foreign = await client.get(url, headers=bob)
    missing = await client.get(f"{URL}/{uuid4()}/video", headers=bob)
    for answer in (foreign, missing):
        assert (answer.status_code, answer.json()["code"]) == (404, "document_not_found")


async def test_all_routes_need_a_login(
    client: AsyncClient, alice: Headers, sessions: Sessions, upload_dir: Path
) -> None:
    async def statuses(headers: Headers) -> set[int]:
        return {
            (await upload(client, headers)).status_code,
            (await client.get(URL, headers=headers)).status_code,
            (await client.get(f"{URL}/{uuid4()}", headers=headers)).status_code,
            (await client.get(f"{URL}/{uuid4()}/thumbnail", headers=headers)).status_code,
            (await client.get(f"{URL}/{uuid4()}/video", headers=headers)).status_code,
        }

    assert await statuses({}) == {401}
    assert await statuses({"Authorization": "Bearer nonsense"}) == {401}
    async with sessions() as session:
        await session.execute(update(User).values(is_active=False))
        await session.commit()
    assert await statuses(alice) == {401}
    assert all_files(upload_dir) == []


# --- Bad files ---


async def test_video_can_be_uploaded_again_after_a_slow_check(
    client: AsyncClient,
    alice: Headers,
    queue: FakeQueue,
    upload_dir: Path,
    temp_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    film = make_video(tmp_path / "a.mp4", 1).read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(file_validation, "_FFPROBE_TIMEOUT_SECONDS", 0)
        slow = await upload(client, alice, film, "a.mp4")

    assert (slow.status_code, slow.json()["code"]) == (503, "video_check_timeout")
    assert "upload it again" in slow.json()["message"]
    assert (await client.get(URL, headers=alice)).json()["items"] == []
    assert queue.queued == all_files(upload_dir) == all_files(temp_dir) == []

    assert (await upload(client, alice, film, "a.mp4")).status_code == 201
    assert len(queue.queued) == 1


@pytest.mark.parametrize(
    ("content", "name", "status", "code"),
    [
        (b"MZ\x90\x00 a program", "a.pdf", 415, "unsupported_file_type"),
        (b"<html><script>alert(1)</script>", "a.png", 415, "unsupported_file_type"),
        (PDF, "a.exe", 415, "unsupported_file_type"),
        (b"", "a.pdf", 422, "empty_file"),
        (PDF + b"x" * 1024**2, "a.pdf", 413, "file_too_large"),
        (MP4, "a.mp4", 422, "invalid_video"),
    ],
)
async def test_bad_file_is_refused_and_nothing_remains(
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    upload_dir: Path,
    temp_dir: Path,
    content: bytes,
    name: str,
    status: int,
    code: str,
) -> None:
    response = await upload(client, alice, content, name)

    assert (response.status_code, response.json()["code"]) == (status, code)
    await assert_nothing_remains(sessions, upload_dir, temp_dir)


async def test_exactly_the_largest_size_is_allowed(client: AsyncClient, alice: Headers) -> None:
    largest = PDF + b"x" * (1024**2 - len(PDF))

    assert (await upload(client, alice, largest)).status_code == 201
    assert (await upload(client, alice, largest + b"x")).status_code == 413


# --- Failures between the disk and the database ---


async def test_storage_failure_saves_no_row(
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    upload_dir: Path,
    temp_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def disk_full(*args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("os.fsync", disk_full)

    response = await upload(client, alice)

    assert (response.status_code, response.json()["code"]) == (503, "storage_unavailable")
    await assert_nothing_remains(sessions, upload_dir, temp_dir)


def break_commit(monkeypatch: pytest.MonkeyPatch, *, after_saving: bool) -> None:
    commit = AsyncSession.commit

    async def broken(session: AsyncSession) -> None:
        if after_saving:
            await commit(session)
        raise ConnectionError("connection lost")

    monkeypatch.setattr(AsyncSession, "commit", broken)


async def test_file_is_deleted_if_the_row_was_not_saved(
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    upload_dir: Path,
    temp_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    break_commit(monkeypatch, after_saving=False)

    response = await upload(client, alice)

    assert response.status_code == 500
    await assert_nothing_remains(sessions, upload_dir, temp_dir)


async def test_file_stays_if_the_row_was_saved_before_the_connection_broke(
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as only_here:
        break_commit(only_here, after_saving=True)
        assert (await upload(client, alice)).status_code == 500

    (row,) = await read_rows(sessions)
    assert (upload_dir / row.storage_key).read_bytes() == PDF
    # The user tries again and gets the document that was saved.
    again = await upload(client, alice)
    assert (again.status_code, again.json()["id"]) == (200, str(row.id))


async def test_file_stays_if_nobody_can_tell(
    client: AsyncClient,
    alice: Headers,
    upload_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    read_logs: ReadLogs,
) -> None:
    async def database_is_down(*args: object) -> bool:
        raise ConnectionError

    break_commit(monkeypatch, after_saving=False)
    monkeypatch.setattr(DocumentRepository, "was_saved", database_is_down)

    assert (await upload(client, alice)).status_code == 500
    assert len(all_files(upload_dir)) == 1
    assert "upload_outcome_unknown" in [line["event"] for line in read_logs()]


async def test_failed_clean_up_does_not_hide_the_first_error(
    service: DocumentService,
    storage: LocalStorage,
    user_id: UUID,
    monkeypatch: pytest.MonkeyPatch,
    read_logs: ReadLogs,
) -> None:
    async def cannot_delete(key: str) -> None:
        raise StorageError

    break_commit(monkeypatch, after_saving=False)
    monkeypatch.setattr(storage, "delete", cannot_delete)

    with pytest.raises(ConnectionError, match="connection lost"):
        await service.upload(user_id, "a.pdf", BytesIO(PDF))
    assert "unused_file_remains" in [line["event"] for line in read_logs()]


def make_row(owner_id: UUID, file_hash: str = "a" * 64) -> Document:
    document_id = uuid4()
    return Document(
        id=document_id,
        owner_id=owner_id,
        filename="a.pdf",
        type=ContentType.PDF,
        size_bytes=1,
        file_hash=file_hash,
        storage_key=f"{owner_id}/{document_id}",
        status=DocumentStatus.QUEUED,
    )


@pytest.mark.parametrize("commits", [True, False])
async def test_was_saved_waits_for_a_transaction_that_is_still_running(
    sessions: Sessions, user_id: UUID, commits: bool
) -> None:
    document = make_row(user_id)
    async with sessions() as writing, sessions() as asking:
        await DocumentRepository(writing).add(document)
        question = asyncio.create_task(DocumentRepository(asking).was_saved(make_copy(document)))
        await asyncio.sleep(0.2)
        assert not question.done()  # a SELECT would already have said "no"

        await (writing.commit() if commits else writing.rollback())
        assert await question is commits


def make_copy(document: Document) -> Document:
    copy = make_row(document.owner_id, document.file_hash)
    copy.id, copy.storage_key = document.id, document.storage_key
    return copy


async def test_was_saved_is_not_fooled_by_another_document_with_the_same_content(
    sessions: Sessions, user_id: UUID
) -> None:
    async with sessions() as session:
        await DocumentRepository(session).add(make_row(user_id))
        await session.commit()
    async with sessions() as session:
        assert await DocumentRepository(session).was_saved(make_row(user_id)) is False


# --- Many things at once ---


async def test_same_file_uploaded_ten_times_at_once_is_stored_once(
    client: AsyncClient,
    alice: Headers,
    sessions: Sessions,
    storage: LocalStorage,
    upload_dir: Path,
    temp_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    save = storage.save
    all_here = asyncio.Barrier(10)

    async def save_together(key: str, source: Path) -> None:
        """Nobody continues until all ten have passed the check for duplicates."""
        async with asyncio.timeout(20):
            await all_here.wait()
        await save(key, source)

    monkeypatch.setattr(storage, "save", save_together)

    responses = await asyncio.gather(*[upload(client, alice) for _ in range(10)])

    assert sorted(response.status_code for response in responses) == [200] * 9 + [201]
    assert len({response.json()["id"] for response in responses}) == 1
    (row,) = await read_rows(sessions)
    assert all_files(upload_dir) == [upload_dir / row.storage_key]
    assert all_files(temp_dir) == []


async def test_slow_upload_holds_no_database_connection(
    client: AsyncClient, alice: Headers, engine: AsyncEngine
) -> None:
    body_started, may_finish = asyncio.Event(), asyncio.Event()

    async def slow_body() -> AsyncIterator[bytes]:
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
        body_started.set()
        await may_finish.wait()
        yield PDF + b"\r\n--b--\r\n"

    headers = alice | {"Content-Type": "multipart/form-data; boundary=b"}
    task = asyncio.create_task(client.post(URL, content=slow_body(), headers=headers))
    await body_started.wait()

    assert isinstance(engine.pool, AsyncAdaptedQueuePool)
    assert engine.pool.checkedout() == 0
    may_finish.set()
    assert (await task).status_code == 201


async def cancel_when(started: asyncio.Event, task: asyncio.Task[Any]) -> None:
    async with asyncio.timeout(10):
        await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


Stage = Callable[..., Any]


@pytest.mark.parametrize("stage", ["receive", "check video", "save file", "save row", "commit"])
async def test_cancelled_upload_leaves_nothing_behind(
    service: DocumentService,
    storage: LocalStorage,
    sessions: Sessions,
    user_id: UUID,
    upload_dir: Path,
    temp_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    content, name = PDF, "a.pdf"
    started = asyncio.Event()
    loop = asyncio.get_running_loop()

    def slowly(original: Stage) -> Stage:
        """For code in a thread: it goes on after the cancellation, and finishes."""

        def wrapper(*args: object) -> object:
            loop.call_soon_threadsafe(started.set)
            time.sleep(0.2)
            return original(*args)

        return wrapper

    async def wait_forever(*args: object) -> None:
        started.set()
        await asyncio.sleep(60)

    if stage == "receive":
        monkeypatch.setattr(documents, "_receive", slowly(documents._receive))
    elif stage == "check video":
        content, name = make_video(tmp_path / "v.mp4", 2).read_bytes(), "a.mp4"
        monkeypatch.setattr(documents, "check_video", slowly(check_video))
    elif stage == "save file":
        monkeypatch.setattr(storage, "_save", slowly(storage._save))
    elif stage == "save row":
        monkeypatch.setattr(DocumentRepository, "add", wait_forever)
    else:
        monkeypatch.setattr(AsyncSession, "commit", wait_forever)

    await cancel_when(started, asyncio.create_task(service.upload(user_id, name, BytesIO(content))))

    await assert_nothing_remains(sessions, upload_dir, temp_dir)
