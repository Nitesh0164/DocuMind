"""Tests for AuthService. A fake in memory stands in for PostgreSQL."""

from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

import app.services.auth
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.core.security import TokenType, verify_password
from app.models import User, UserRole
from app.repositories.user import DuplicateEmailError
from app.services.auth import AuthService, EmailTakenError, InvalidCredentialsError
from tests.conftest import ReadLogs

NAME = "Anna Muster"
EMAIL = "a@example.com"
PASSWORD = SecretStr("correct horse battery")


class FakeDatabase:
    """Plays both roles the service needs: the user store and the transaction."""

    def __init__(self) -> None:
        self.users: list[User] = []
        self.commits = 0
        self.someone_was_faster = False

    async def get_by_id(self, user_id: UUID) -> User | None:
        return next((user for user in self.users if user.id == user_id), None)

    async def get_by_email(self, email: str) -> User | None:
        return next((user for user in self.users if user.email == email), None)

    async def add(self, user: User) -> None:
        if self.someone_was_faster:
            raise DuplicateEmailError
        user.id = uuid4()  # the real database layer fills these in
        user.is_active = True
        self.users.append(user)

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def database() -> FakeDatabase:
    return FakeDatabase()


@pytest.fixture
def service(database: FakeDatabase) -> AuthService:
    return AuthService(database, database, get_settings())


async def test_register_saves_a_normal_user_with_a_hash(
    service: AuthService, database: FakeDatabase
) -> None:
    user = await service.register(NAME, EMAIL, PASSWORD)

    assert (user.full_name, user.role) == (NAME, UserRole.USER)
    assert user.password_hash is not None
    assert await verify_password(PASSWORD, user.password_hash)
    assert database.users == [user]
    assert database.commits == 1


async def test_taken_email_is_refused(service: AuthService, database: FakeDatabase) -> None:
    await service.register(NAME, EMAIL, PASSWORD)

    with pytest.raises(EmailTakenError):
        await service.register(NAME, EMAIL, PASSWORD)
    assert database.commits == 1


async def test_losing_a_race_for_an_email_gives_the_same_error(
    service: AuthService, database: FakeDatabase
) -> None:
    database.someone_was_faster = True

    with pytest.raises(EmailTakenError):
        await service.register(NAME, EMAIL, PASSWORD)
    assert database.commits == 0


async def test_every_login_failure_gives_the_same_answer_after_the_same_work(
    service: AuthService, database: FakeDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    await service.register(NAME, EMAIL, PASSWORD)
    inactive = await service.register(NAME, "inactive@example.com", PASSWORD)
    inactive.is_active = False

    checked_hashes: list[str] = []

    async def spy(password: SecretStr, password_hash: str) -> bool:
        checked_hashes.append(password_hash)
        return await verify_password(password, password_hash)

    monkeypatch.setattr(app.services.auth, "verify_password", spy)

    answers = set()
    for email, password in [
        (EMAIL, SecretStr("wrong password")),
        ("unknown@example.com", PASSWORD),
        ("inactive@example.com", PASSWORD),
    ]:
        with pytest.raises(InvalidCredentialsError) as error:
            await service.login(email, password)
        answers.add((error.value.status_code, error.value.code, error.value.message))

    assert len(answers) == 1
    # Each attempt did one real Argon2 check with the same cost, so the time is similar.
    assert [value.split("$")[3] for value in checked_hashes] == ["m=19456,t=2,p=1"] * 3


async def test_account_without_a_password_cannot_be_opened_with_any_password(
    service: AuthService, database: FakeDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An account that was made with Google has no password. It answers like an email that
    nobody has: the same error after the same slow check, so nobody learns that it exists."""
    await database.add(User(email="google@example.com", password_hash=None, google_sub="123"))
    await service.register(NAME, EMAIL, PASSWORD)
    checked: list[str] = []
    real_check = verify_password

    async def spy(password: SecretStr, password_hash: str) -> bool:
        checked.append(password_hash)
        return await real_check(password, password_hash)

    monkeypatch.setattr(app.services.auth, "verify_password", spy)

    answers = set()
    for email, password in [
        ("google@example.com", SecretStr("")),
        ("google@example.com", SecretStr("None")),
        ("google@example.com", PASSWORD),
        ("unknown@example.com", PASSWORD),
    ]:
        with pytest.raises(InvalidCredentialsError) as error:
            await service.login(email, password)
        answers.add((error.value.status_code, error.value.code, error.value.message))

    assert answers == {(401, "invalid_credentials", "Email or password is incorrect")}
    # One real Argon2 check each time, against the hash that belongs to nobody.
    assert len(checked) == 4
    assert len(set(checked)) == 1
    assert checked[0].split("$")[3] == "m=19456,t=2,p=1"


async def test_login_returns_two_working_tokens(service: AuthService) -> None:
    user = await service.register(NAME, EMAIL, PASSWORD)

    tokens = await service.login(EMAIL, PASSWORD)

    assert await service.get_user_for_token(tokens.access_token, TokenType.ACCESS) is user
    assert await service.get_user_for_token(tokens.refresh_token, TokenType.REFRESH) is user
    assert tokens.expires_in == 15 * 60


async def test_refresh_returns_a_new_access_token_only(service: AuthService) -> None:
    user = await service.register(NAME, EMAIL, PASSWORD)
    tokens = await service.login(EMAIL, PASSWORD)

    renewed = await service.refresh(tokens.refresh_token)

    assert await service.get_user_for_token(renewed.access_token, TokenType.ACCESS) is user
    assert "refresh_token" not in renewed.model_dump()
    with pytest.raises(AuthenticationError):
        await service.refresh(tokens.access_token)


@pytest.mark.parametrize("what_happened", ["deactivated", "deleted"])
async def test_valid_tokens_stop_working_when_the_account_does(
    service: AuthService, database: FakeDatabase, what_happened: str
) -> None:
    user = await service.register(NAME, EMAIL, PASSWORD)
    tokens = await service.login(EMAIL, PASSWORD)

    if what_happened == "deleted":
        database.users.clear()
    else:
        user.is_active = False

    with pytest.raises(AuthenticationError):
        await service.get_user_for_token(tokens.access_token, TokenType.ACCESS)
    with pytest.raises(AuthenticationError):
        await service.refresh(tokens.refresh_token)


async def test_logs_name_the_user_by_id_and_hold_no_secrets(
    service: AuthService, read_logs: ReadLogs
) -> None:
    user = await service.register(NAME, EMAIL, PASSWORD)
    tokens = await service.login(EMAIL, PASSWORD)
    with pytest.raises(InvalidCredentialsError):
        await service.login("unknown@example.com", SecretStr("wrong password"))

    lines = read_logs()
    assert [(line["event"], line["user_id"]) for line in lines] == [
        ("user_registered", str(user.id)),
        ("login_succeeded", str(user.id)),
        ("login_failed", None),
    ]
    assert user.password_hash is not None
    for secret in [
        NAME,
        "@example.com",
        PASSWORD.get_secret_value(),
        "wrong password",
        user.password_hash,
        tokens.access_token,
        tokens.refresh_token,
    ]:
        assert secret not in str(lines)
