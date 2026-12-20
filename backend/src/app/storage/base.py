"""What every storage has in common."""

from http import HTTPStatus
from pathlib import Path
from typing import Protocol

from app.core.exceptions import AppError


class StorageError(AppError):
    """The file could not be saved or deleted, for example because the disk is full."""

    status_code = HTTPStatus.SERVICE_UNAVAILABLE
    code = "storage_unavailable"

    def __init__(self) -> None:
        super().__init__("Files cannot be stored right now. Please try again later.")


class StoredFileMissingError(Exception):
    """There is no file under this key."""


def thumbnail_key(storage_key: str) -> str:
    """Where the small copy of an image is, next to its original."""
    return f"{storage_key}-thumbnail"


class Storage(Protocol):
    """Keeps files under a key, such as "owner/document"."""

    async def save(self, key: str, source: Path) -> None:
        """Copy a local file into the storage: completely, or not at all."""
        ...

    async def load(self, key: str, target: Path) -> None:
        """Copy a file out of the storage. Raises StoredFileMissingError if there is none."""
        ...

    async def exists(self, key: str) -> bool: ...

    async def delete(self, key: str) -> None:
        """Remove a file, and what an interrupted save() has left of it. It is fine if
        there is nothing."""
        ...

    async def anything_left(self, key: str) -> bool:
        """Is the file there, or something that an interrupted save() has left of it?"""
        ...
