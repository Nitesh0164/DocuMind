"""The safety check of the test database. Needs no Docker."""

import pytest

from tests.integration.conftest import DEFAULT_TEST_DATABASE_URL, parse_test_database_url


def test_default_test_database_is_accepted() -> None:
    assert parse_test_database_url(DEFAULT_TEST_DATABASE_URL).database == "documind_test"


@pytest.mark.parametrize("name", ["documind", "postgres", "test", "", "my_test_data", 'a"_test'])
def test_other_databases_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="must end in"):
        parse_test_database_url(f"postgresql+asyncpg://u:p@127.0.0.1:5433/{name}")
