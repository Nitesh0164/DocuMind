"""The address check that protects other databases. Needs no Docker."""

import pytest

from tests.integration.conftest import DEFAULT_TEST_DATABASE_URL, parse_test_database_url

GOOD = "postgresql+asyncpg://u:hunter2@127.0.0.1:5433/documind_test"


@pytest.mark.parametrize("url", [DEFAULT_TEST_DATABASE_URL, GOOD])
def test_the_test_database_is_accepted_with_any_login(url: str) -> None:
    assert parse_test_database_url(url).database == "documind_test"


@pytest.mark.parametrize(
    "url",
    [
        GOOD.replace("documind_test", "documind"),  # development data
        GOOD.replace("documind_test", "postgres"),
        GOOD.replace("documind_test", "other_test"),
        GOOD.replace("documind_test", ""),
        GOOD.replace("5433", "5432"),  # a PostgreSQL installed on Windows
        GOOD.replace(":5433", ""),
        GOOD.replace("127.0.0.1", "db.example.com"),
        GOOD.replace("127.0.0.1", "localhost"),
        GOOD.replace("+asyncpg", ""),
        GOOD + "?host=db.example.com",
        GOOD + "?port=5432",
    ],
)
def test_everything_else_is_refused_without_showing_the_password(url: str) -> None:
    with pytest.raises(ValueError, match="Not the test database|not allowed") as error:
        parse_test_database_url(url)

    assert "hunter2" not in str(error.value)
