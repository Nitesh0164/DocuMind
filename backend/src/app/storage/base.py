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


class Storage(Protocol):
    """Keeps files under a key, such as "owner/document". Phase 3.2 adds reading."""

    async def save(self, key: str, source: Path) -> None:
        """Copy a local file into the storage: completely, or not at all."""
        ...

    async def delete(self, key: str) -> None:
        """Remove a file. It is fine if there is none."""
        ...
