"""Tests for the parts of the cost guard that need no database."""

from datetime import UTC, datetime

from app.services.cost_guard import DailyLimitError, seconds_until_tomorrow


def test_waiting_time_ends_just_after_midnight_utc() -> None:
    assert seconds_until_tomorrow(datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)) == 2
    assert seconds_until_tomorrow(datetime(2026, 12, 16, tzinfo=UTC)) == 24 * 60 * 60 + 1


def test_error_tells_the_client_when_to_come_back() -> None:
    error = DailyLimitError()

    assert (error.status_code, error.code) == (429, "daily_limit_reached")
    assert error.headers is not None
    assert 0 < int(error.headers["Retry-After"]) <= 24 * 60 * 60 + 1
