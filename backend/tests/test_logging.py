"""Tests for JSON logging."""

import logging

from structlog.contextvars import bound_contextvars

from app.core.logging import get_logger
from tests.conftest import ReadLogs


def test_our_log_lines_are_json_with_fields(read_logs: ReadLogs) -> None:
    get_logger("test").info("document_indexed", pages=12)

    [line] = read_logs()
    assert line["event"] == "document_indexed"
    assert line["pages"] == 12
    assert line["level"] == "info"
    assert line["logger"] == "test"
    assert line["timestamp"].endswith("Z")


def test_library_log_lines_are_json_with_the_request_id(read_logs: ReadLogs) -> None:
    with bound_contextvars(request_id="abc"):
        logging.getLogger("some.library").warning("took %d seconds", 3)

    [line] = read_logs()
    assert line["event"] == "took 3 seconds"
    assert line["level"] == "warning"
    assert line["request_id"] == "abc"


def test_lines_below_the_level_are_dropped(read_logs: ReadLogs) -> None:
    get_logger("test").debug("too_detailed")

    assert read_logs() == []


def test_traceback_is_one_field_without_local_variables(read_logs: ReadLogs) -> None:
    def fail() -> None:
        password = "hunter" + "2"
        raise ValueError(len(password))

    try:
        fail()
    except ValueError:
        get_logger("test").exception("failed")

    [line] = read_logs()
    assert "ValueError: 7" in line["exception"]
    assert "hunter2" not in str(line)
