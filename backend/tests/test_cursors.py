"""Tests for the cursors of lists that are read page by page."""

import base64
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app.services.cursors import InvalidCursorError, decode_cursor, encode_cursor

MOMENT = datetime(2026, 12, 19, 10, 30, 15, 123456, tzinfo=UTC)
ROW = UUID("0e1f6a52-7c7b-4a0c-9f3c-2f6a7b8c9d10")


def cursor_of(text: str) -> str:
    """A cursor as a client could build it by hand."""
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def test_cursor_gives_back_exactly_the_moment_and_the_row() -> None:
    assert decode_cursor(encode_cursor(MOMENT, ROW)) == (MOMENT, ROW)


def test_moment_keeps_its_microseconds() -> None:
    """Two rows of the same second are still told apart. Otherwise a page would skip one."""
    earlier = encode_cursor(MOMENT, ROW)
    later = encode_cursor(MOMENT + timedelta(microseconds=1), ROW)

    assert earlier != later
    assert decode_cursor(later)[0] - decode_cursor(earlier)[0] == timedelta(microseconds=1)


def test_moment_of_another_time_zone_is_the_same_moment_in_utc() -> None:
    india = timezone(timedelta(hours=5, minutes=30))

    moment, _ = decode_cursor(encode_cursor(MOMENT.astimezone(india), ROW))

    assert moment == MOMENT
    assert moment.tzinfo is UTC


def test_cursor_can_stand_in_an_address_without_escaping() -> None:
    for _ in range(20):  # the padding depends on the length, and "+" and "/" on the content
        cursor = encode_cursor(MOMENT, uuid4())

        assert cursor.isascii()
        assert not set(cursor) & set("=+/ &?#%")


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "x",
        "not a cursor",
        "ä",  # not ASCII
        "!!!!",
        cursor_of("no separator"),
        cursor_of(f"|{ROW}"),  # no moment
        cursor_of(f"{MOMENT.isoformat()}|"),  # no row
        cursor_of(f"{MOMENT.isoformat()}|not-a-uuid"),
        cursor_of(f"yesterday|{ROW}"),
        cursor_of(f"{ROW}|{MOMENT.isoformat()}"),  # the wrong way round
        # A moment without a time zone, or with another one: we never make such a cursor.
        cursor_of(f"2026-12-19T10:30:15|{ROW}"),
        cursor_of(f"2026-12-19T10:30:15+05:30|{ROW}"),
        cursor_of(f"{MOMENT.isoformat()}|{ROW}|more"),
        base64.urlsafe_b64encode(b"\xff\xfe\xfd").decode(),  # not text
        encode_cursor(MOMENT, ROW)[:-3],  # cut off
        encode_cursor(MOMENT, ROW) + "'; DROP TABLE users; --",
    ],
)
def test_text_that_we_did_not_make_is_refused(cursor: str) -> None:
    with pytest.raises(InvalidCursorError) as caught:
        decode_cursor(cursor)

    error = caught.value
    assert (error.status_code, error.code) == (422, "invalid_cursor")
    # The message says what to do, and repeats nothing of what was sent.
    assert error.message == "This cursor is not valid. Start again without it."
    assert error.__cause__ is None  # no detail of the parsing travels with it
