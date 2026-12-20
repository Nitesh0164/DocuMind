"""Cursors for lists that are read page by page.

A cursor says where the next page starts: after the row with this time and this ID. Page
numbers would not work for lists that grow at the top: a new row moves all others down, so
the next page would show one of them twice.
"""

import base64
from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

from app.core.exceptions import AppError


class InvalidCursorError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_cursor"

    def __init__(self) -> None:
        super().__init__("This cursor is not valid. Start again without it.")


def encode_cursor(moment: datetime, row_id: UUID) -> str:
    """Base64 is not a protection. It only tells clients: pass it back, do not read it."""
    value = f"{moment.astimezone(UTC).isoformat()}|{row_id}"
    return base64.urlsafe_b64encode(value.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padding = "=" * (-len(cursor) % 4)
        value = base64.urlsafe_b64decode(cursor + padding).decode()
        moment, _, row_id = value.partition("|")
        at = datetime.fromisoformat(moment)
        if at.tzinfo is not UTC:  # everything else was not made by us
            raise InvalidCursorError
        return at, UUID(row_id)
    except ValueError:
        raise InvalidCursorError from None
