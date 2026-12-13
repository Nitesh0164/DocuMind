"""Tests for the database engine. Nothing connects."""

from app.core.config import get_settings
from app.core.database import create_engine


async def test_errors_never_show_the_values_of_a_statement() -> None:
    """They could hold an email or a password hash, and errors end up in the logs."""
    engine = create_engine(get_settings())

    assert engine.sync_engine.hide_parameters
    await engine.dispose()
