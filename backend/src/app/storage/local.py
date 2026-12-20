"""Keeps files in a folder on this machine."""

import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

from app.core.logging import get_logger
from app.core.threads import run_in_thread
from app.storage.base import StorageError, StoredFileMissingError

logger = get_logger(__name__)

# Folder and file name. No dots, so "..", and no backslashes or drive letters either.
_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}/[A-Za-z0-9_-]{1,64}")
_PART = ".part"


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self._root = root

    async def save(self, key: str, source: Path) -> None:
        await run_in_thread(self._save, key, source)

    async def load(self, key: str, target: Path) -> None:
        await run_in_thread(self._load, key, target)

    async def exists(self, key: str) -> bool:
        return await run_in_thread(lambda: self._locate(key).is_file())

    async def delete(self, key: str) -> None:
        await run_in_thread(self._delete, key)

    async def anything_left(self, key: str) -> bool:
        return await run_in_thread(self._anything_left, key)

    def _locate(self, key: str) -> Path:
        """Turn a key into a path, and make sure that it stays in our folder."""
        if not _KEY.fullmatch(key):
            raise ValueError("Invalid storage key")
        root = self._root.resolve()
        path = root / key
        # A link in place of the owner's folder would lead somewhere else. resolve()
        # follows links, so the result would be a different path.
        if path.parent.resolve() != path.parent:
            logger.error("storage_folder_is_a_link", storage_key=key)
            raise StorageError
        return path

    def _save(self, key: str, source: Path) -> None:
        try:
            self._root.mkdir(parents=True, exist_ok=True)
            self._locate(key).parent.mkdir(mode=0o700, exist_ok=True)
            target = self._locate(key)  # again, now that the folder surely exists
            if os.path.lexists(target):  # also true for a broken link
                raise FileExistsError
            self._copy(source, target)
        except OSError as error:
            # Not the message: it contains paths of the server.
            logger.error("storage_failed", storage_key=key, error_type=type(error).__name__)
            raise StorageError from None

    def _copy(self, source: Path, target: Path) -> None:
        """Write to a second name first. The final name appears only when all is written.

        The second name starts with the final one. If the program dies during the copy,
        the part stays, and _delete() finds it by that name.
        """
        partial = target.with_name(f"{target.name}.{uuid4().hex}{_PART}")
        # O_EXCL: the file must be new, so an existing link is never followed.
        descriptor = os.open(
            partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600
        )
        try:
            with open(descriptor, "wb") as output, source.open("rb") as original:
                shutil.copyfileobj(original, output)
                output.flush()
                os.fsync(output.fileno())  # really on the disk, not only in memory
            os.replace(partial, target)
            _sync_folder(target.parent)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise

    def _load(self, key: str, target: Path) -> None:
        try:
            path = self._locate(key)
            if path.is_symlink():  # we never create links
                raise StorageError
            shutil.copyfile(path, target)
        except FileNotFoundError:
            raise StoredFileMissingError from None
        except OSError as error:
            logger.error("storage_failed", storage_key=key, error_type=type(error).__name__)
            raise StorageError from None

    def _delete(self, key: str) -> None:
        try:
            path = self._locate(key)
            path.unlink(missing_ok=True)  # removes a link, never its target
            # A copy that still runs loses its part here, and fails when it wants to give
            # it the final name. That is right: the file is not wanted any more.
            for part in _parts_of(path):
                part.unlink(missing_ok=True)
        except OSError as error:
            logger.error("storage_failed", storage_key=key, error_type=type(error).__name__)
            raise StorageError from None

    def _anything_left(self, key: str) -> bool:
        try:
            path = self._locate(key)
            return os.path.lexists(path) or bool(_parts_of(path))
        except OSError as error:
            logger.error("storage_failed", storage_key=key, error_type=type(error).__name__)
            raise StorageError from None


def _parts_of(path: Path) -> list[Path]:
    """What interrupted copies have left of this file. A key has no dot, so the name of
    one file is never the beginning of the name of another: "a." does not begin
    "a-thumbnail.x.part"."""
    if not path.parent.is_dir():
        return []
    start = f"{path.name}."
    return [
        entry
        for entry in path.parent.iterdir()
        if entry.name.startswith(start) and entry.name.endswith(_PART)
    ]


def _sync_folder(folder: Path) -> None:
    """Put the new name on the disk too. Windows does this by itself."""
    if os.name == "posix":
        descriptor = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
