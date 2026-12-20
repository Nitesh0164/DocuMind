"""Tests for LocalStorage."""

import asyncio
import os
import shutil
import threading
from pathlib import Path
from typing import BinaryIO

import pytest

from app.storage.base import Storage, StorageError, StoredFileMissingError
from app.storage.local import LocalStorage
from tests.conftest import ReadLogs
from tests.files import all_files, link_folder

KEY = "owner/document"
# Includes characters that a text mode would change.
CONTENT = b"line 1\r\nline 2\n\x1a\x00"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "uploads"


@pytest.fixture
def storage(root: Path) -> Storage:
    return LocalStorage(root)


def make_folder(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "source"
    path.write_bytes(CONTENT)
    return path


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """A folder next to ours, with a file that nobody may touch."""
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "document").write_bytes(b"private")
    return folder


async def test_file_is_saved_unchanged_and_deleted(
    storage: Storage, root: Path, source: Path
) -> None:
    await storage.save(KEY, source)
    assert all_files(root) == [root / "owner" / "document"]
    assert (root / "owner" / "document").read_bytes() == CONTENT
    if os.name == "posix":
        assert (root / "owner" / "document").stat().st_mode & 0o777 == 0o600
        assert (root / "owner").stat().st_mode & 0o777 == 0o700

    await storage.delete(KEY)
    await storage.delete(KEY)  # already gone is fine
    assert all_files(root) == []


async def test_file_can_be_loaded(storage: Storage, source: Path, tmp_path: Path) -> None:
    await storage.save(KEY, source)
    target = tmp_path / "copy"

    await storage.load(KEY, target)

    assert all_files(tmp_path / "uploads") != []
    assert target.read_bytes() == CONTENT
    assert await storage.exists(KEY)


async def test_missing_file_is_reported(storage: Storage, tmp_path: Path) -> None:
    assert not await storage.exists(KEY)
    with pytest.raises(StoredFileMissingError):
        await storage.load(KEY, tmp_path / "copy")


async def test_linked_folder_is_not_read(
    storage: Storage, root: Path, outside: Path, tmp_path: Path
) -> None:
    link_folder(make_folder(root) / "owner", outside)

    with pytest.raises(StorageError):
        await storage.load(KEY, tmp_path / "copy")


@pytest.mark.skipif(os.name == "nt", reason="Windows needs special rights for file links")
async def test_linked_file_is_not_read(
    storage: Storage, root: Path, outside: Path, tmp_path: Path
) -> None:
    (make_folder(root / "owner") / "document").symlink_to(outside / "document")

    with pytest.raises(StorageError):
        await storage.load(KEY, tmp_path / "copy")


@pytest.mark.parametrize(
    "key",
    [
        "../outside/document",
        "owner/..",
        "owner/../../outside",
        "..\\outside\\document",
        "/etc/passwd",
        "C:/Windows/x",
        "owner",
        "owner/",
        "owner/a/b",
        "owner/a.txt",
        "owner/document\n",
        "owner/\x00",
        "",
    ],
)
async def test_key_that_is_not_ours_is_refused(
    storage: Storage, source: Path, outside: Path, key: str
) -> None:
    with pytest.raises(ValueError, match="Invalid storage key"):
        await storage.save(key, source)
    with pytest.raises(ValueError, match="Invalid storage key"):
        await storage.delete(key)
    assert (outside / "document").read_bytes() == b"private"


async def test_linked_owner_folder_is_not_followed(
    storage: Storage, root: Path, source: Path, outside: Path
) -> None:
    link_folder(make_folder(root) / "owner", outside)

    with pytest.raises(StorageError):
        await storage.save("owner/new", source)
    with pytest.raises(StorageError):
        await storage.delete(KEY)

    assert [path.name for path in all_files(outside)] == ["document"]


async def test_link_in_place_of_the_file_is_not_followed(
    storage: Storage, root: Path, source: Path, outside: Path
) -> None:
    link_folder(make_folder(root / "owner") / "document", outside)

    with pytest.raises(StorageError):
        await storage.save(KEY, source)

    assert (outside / "document").read_bytes() == b"private"
    assert len(all_files(outside)) == 1


async def test_existing_file_is_never_replaced(
    storage: Storage, root: Path, source: Path, tmp_path: Path
) -> None:
    await storage.save(KEY, source)
    other = tmp_path / "other"
    other.write_bytes(b"other")

    with pytest.raises(StorageError):
        await storage.save(KEY, other)

    assert (root / "owner" / "document").read_bytes() == CONTENT


@pytest.mark.parametrize("broken_step", ["shutil.copyfileobj", "os.fsync", "os.replace"])
async def test_full_disk_leaves_nothing_behind(
    storage: Storage,
    root: Path,
    source: Path,
    monkeypatch: pytest.MonkeyPatch,
    read_logs: ReadLogs,
    broken_step: str,
) -> None:
    def fail(original: object, target: object = None, *args: object) -> None:
        if broken_step == "shutil.copyfileobj":
            assert hasattr(target, "write")
            target.write(b"half of the")
        raise OSError(28, "No space left on device", "/secret/server/path")

    monkeypatch.setattr(broken_step, fail)

    with pytest.raises(StorageError) as raised:
        await storage.save(KEY, source)

    assert all_files(root) == []
    assert (raised.value.status_code, raised.value.code) == (503, "storage_unavailable")
    assert "storage_failed" in str(read_logs())
    assert "secret" not in str(read_logs())


async def test_cancelled_save_leaves_no_partial_file(
    storage: Storage, root: Path, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, may_finish = threading.Event(), threading.Event()
    copy = shutil.copyfileobj

    def slow_copy(original: BinaryIO, target: BinaryIO) -> None:
        started.set()
        assert may_finish.wait(5)
        copy(original, target)

    monkeypatch.setattr(shutil, "copyfileobj", slow_copy)
    task = asyncio.create_task(storage.save(KEY, source))
    assert await asyncio.to_thread(started.wait, 5)
    task.cancel()
    may_finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task

    # Complete, because a thread cannot be stopped. DocumentService then deletes it.
    assert all_files(root) == [root / "owner" / "document"]


async def test_delete_also_removes_what_an_interrupted_save_has_left(
    storage: Storage, source: Path, root: Path
) -> None:
    """A program that dies during a copy leaves a part with a random name."""
    await storage.save(KEY, source)
    await storage.save("owner/document-thumbnail", source)
    await storage.save("owner/document2", source)
    folder = root / "owner"
    parts = [folder / "document.0123abcd.part", folder / "document.ffff0000.part"]
    others = [folder / "document-thumbnail.0123abcd.part", folder / "document2.0123abcd.part"]
    for part in [*parts, *others]:
        part.write_bytes(b"half")

    assert await storage.anything_left(KEY)
    await storage.delete(KEY)

    assert not await storage.anything_left(KEY)
    # Only the file under this key and its own parts. Not those of names that begin alike.
    assert sorted(path.name for path in folder.iterdir()) == [
        "document-thumbnail",
        "document-thumbnail.0123abcd.part",
        "document2",
        "document2.0123abcd.part",
    ]


async def test_part_alone_counts_as_something_left(storage: Storage, root: Path) -> None:
    assert not await storage.anything_left(KEY)  # not even the folder is there
    make_folder(root / "owner")
    assert not await storage.anything_left(KEY)

    (root / "owner" / "document.0123abcd.part").write_bytes(b"half")

    assert not await storage.exists(KEY)
    assert await storage.anything_left(KEY)
    await storage.delete(KEY)
    assert not await storage.anything_left(KEY)


async def test_key_that_is_not_ours_is_refused_when_looking_for_parts(storage: Storage) -> None:
    with pytest.raises(ValueError, match="Invalid storage key"):
        await storage.anything_left("../document")
