"""Tests for tools/make_secrets.py, which creates the secret files of production."""

from pathlib import Path

import make_secrets
import pytest
from pydantic import ValidationError

from app.core.config import Settings

NAMES = {
    "jwt_secret",
    "postgres_password",
    "redis_password",
    "database_url",
    "redis_url",
    "openai_api_key",
    "tavily_api_key",
    "langfuse_public_key",
    "langfuse_secret_key",
}
APP_SECRETS = ["JWT_SECRET", "OPENAI_API_KEY", "DATABASE_URL", "REDIS_URL"]


def read(folder: Path, name: str) -> str:
    return (folder / name).read_text(encoding="utf-8").strip()


def test_writes_every_file_the_compose_file_names(tmp_path: Path) -> None:
    folder = tmp_path / "secrets"

    written = make_secrets.make_secrets(folder)

    assert set(written) == NAMES
    assert {path.name for path in folder.iterdir()} == NAMES


def test_addresses_hold_the_same_passwords_as_the_servers_get(tmp_path: Path) -> None:
    make_secrets.make_secrets(tmp_path)

    database = read(tmp_path, "postgres_password")
    redis = read(tmp_path, "redis_password")
    assert read(tmp_path, "database_url") == (
        f"postgresql+asyncpg://documind:{database}@postgres:5432/documind"
    )
    assert read(tmp_path, "redis_url") == f"redis://:{redis}@redis:6379/0"


def test_secrets_are_long_and_different_each_time(tmp_path: Path) -> None:
    make_secrets.make_secrets(tmp_path / "a")
    make_secrets.make_secrets(tmp_path / "b")

    for name in make_secrets.RANDOM:
        first, second = read(tmp_path / "a", name), read(tmp_path / "b", name)
        assert len(first) == 64  # 32 random bytes
        assert first != second
    assert len({read(tmp_path / "a", name) for name in make_secrets.RANDOM}) == 3


def test_second_run_changes_nothing(tmp_path: Path) -> None:
    make_secrets.make_secrets(tmp_path)
    before = {name: read(tmp_path, name) for name in NAMES}

    assert make_secrets.make_secrets(tmp_path) == []
    assert {name: read(tmp_path, name) for name in NAMES} == before


def test_missing_address_is_built_from_the_password_that_exists(tmp_path: Path) -> None:
    """Somebody deleted database_url. The new one must fit the old password: the database
    still has it."""
    make_secrets.make_secrets(tmp_path)
    password = read(tmp_path, "postgres_password")
    (tmp_path / "database_url").chmod(0o600)
    (tmp_path / "database_url").unlink()

    assert make_secrets.make_secrets(tmp_path) == ["database_url"]
    assert f":{password}@postgres" in read(tmp_path, "database_url")
    assert read(tmp_path, "postgres_password") == password


def test_output_names_files_and_never_a_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["make_secrets.py", str(tmp_path)])

    assert make_secrets.main() == 0

    shown = capsys.readouterr().out
    assert "jwt_secret" in shown
    assert "TO DO: put your real OpenAI key" in shown
    for name in (*make_secrets.RANDOM, "database_url", "redis_url"):
        assert read(tmp_path, name) not in shown


def test_app_refuses_to_start_until_the_real_openai_key_is_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in APP_SECRETS:
        monkeypatch.delenv(name)
    make_secrets.make_secrets(tmp_path)

    with pytest.raises(ValidationError, match="OPENAI_API_KEY is still the example value"):
        Settings(_env_file=None, _secrets_dir=tmp_path)


def test_app_starts_from_the_files_once_the_key_is_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (*APP_SECRETS, "TAVILY_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    make_secrets.make_secrets(tmp_path)
    # No chmod first: a file that a person must fill in can be written by its owner.
    (tmp_path / "openai_api_key").write_text("sk-not-a-real-key\n", encoding="utf-8")

    settings = Settings(_env_file=None, _secrets_dir=tmp_path)

    assert settings.database_url.password == read(tmp_path, "postgres_password")
    assert settings.redis_url.password == read(tmp_path, "redis_password")
    assert settings.jwt_secret.get_secret_value() == read(tmp_path, "jwt_secret")
    # An empty file means "no key", as an empty variable does.
    assert settings.tavily_api_key is None
    assert settings.langfuse_public_key is None
    assert settings.langfuse_secret_key is None
