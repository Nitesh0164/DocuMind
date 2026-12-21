"""Tests for AuthService. A fake in memory stands in for PostgreSQL."""

from uuid import UUID, uuid4

import jwt
import pytest
from pydantic import SecretStr

import app.services.auth
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.core.security import TokenType, verify_password
from app.models import User, UserRole
from app.repositories.user import DuplicateEmailError
from app.services.auth import (
    AuthService,
    EmailTakenError,
    InvalidCredentialsError,
    Login,
    RegistrationClosedError,
    UnknownAccountError,
)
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


# --- a server that accepts no new accounts ---


def closed(database: FakeDatabase) -> AuthService:
    settings = get_settings().model_copy(update={"registration_enabled": False})
    return AuthService(database, database, settings)


async def test_closed_server_refuses_registration_before_it_looks_at_the_email(
    database: FakeDatabase, service: AuthService, read_logs: ReadLogs
) -> None:
    await service.create_account(NAME, EMAIL, PASSWORD, UserRole.USER)

    answers = set()
    for email in (EMAIL, "new@example.com"):  # one has an account, one has none
        with pytest.raises(RegistrationClosedError) as error:
            await closed(database).register(NAME, email, PASSWORD)
        answers.add((error.value.status_code, error.value.code, error.value.message))

    assert answers == {(403, "registration_closed", "New accounts cannot be made on this server.")}
    assert len(database.users) == 1
    assert [line["event"] for line in read_logs()][-2:] == ["registration_refused"] * 2


async def test_closed_server_still_logs_in_the_accounts_that_exist(database: FakeDatabase) -> None:
    service = closed(database)
    user = await service.create_account(NAME, EMAIL, PASSWORD, UserRole.USER)

    tokens = await service.login(EMAIL, PASSWORD)

    assert await service.get_user_for_token(tokens.access_token, TokenType.ACCESS) is user


@pytest.mark.parametrize("role", list(UserRole))
async def test_owner_can_make_an_account_of_any_role_on_a_closed_server(
    database: FakeDatabase, role: UserRole
) -> None:
    user = await closed(database).create_account(NAME, EMAIL, PASSWORD, role)

    assert (user.email, user.role) == (EMAIL, role)
    assert user.password_hash is not None
    assert await verify_password(PASSWORD, user.password_hash)
    with pytest.raises(EmailTakenError):
        await closed(database).create_account(NAME, EMAIL, PASSWORD, role)


async def test_new_password_replaces_the_old_one(service: AuthService) -> None:
    await service.register(NAME, EMAIL, PASSWORD)
    new = SecretStr("another long password")

    await service.set_password(EMAIL, new)

    with pytest.raises(InvalidCredentialsError):
        await service.login(EMAIL, PASSWORD)
    assert (await service.login(EMAIL, new)).access_token


async def test_closed_account_is_refused_at_once_and_can_be_opened_again(
    service: AuthService,
) -> None:
    user = await service.register(NAME, EMAIL, PASSWORD)
    tokens = await service.login(EMAIL, PASSWORD)

    await service.set_active(EMAIL, active=False)
    with pytest.raises(AuthenticationError):
        await service.get_user_for_token(tokens.access_token, TokenType.ACCESS)
    with pytest.raises(InvalidCredentialsError):
        await service.login(EMAIL, PASSWORD)

    await service.set_active(EMAIL, active=True)
    assert await service.get_user_for_token(tokens.access_token, TokenType.ACCESS) is user


async def test_owner_commands_say_when_no_account_has_the_email(service: AuthService) -> None:
    with pytest.raises(UnknownAccountError):
        await service.set_password("nobody@example.com", PASSWORD)
    with pytest.raises(UnknownAccountError):
        await service.set_active("nobody@example.com", active=False)
    with pytest.raises(UnknownAccountError):
        await service.find_account("nobody@example.com")


async def test_password_change_is_logged_without_the_password(
    service: AuthService, read_logs: ReadLogs
) -> None:
    await service.register(NAME, EMAIL, PASSWORD)
    await service.set_password(EMAIL, SecretStr("another long password"))

    logs = str(read_logs())
    assert "password_changed" in logs
    assert "another long password" not in logs
    assert EMAIL not in logs


# --- a demo account: one user, many logins ---


async def test_each_login_to_a_demo_account_is_a_visitor_of_its_own(service: AuthService) -> None:
    demo = await service.create_account(NAME, EMAIL, PASSWORD, UserRole.DEMO)

    first, second = await service.login(EMAIL, PASSWORD), await service.login(EMAIL, PASSWORD)
    one = await service.get_login_for_token(first.access_token, TokenType.ACCESS)
    other = await service.get_login_for_token(second.access_token, TokenType.ACCESS)

    assert one.user is demo
    assert other.user is demo
    assert one.visitor_id is not None
    assert other.visitor_id is not None
    assert one.visitor_id != other.visitor_id


async def test_demo_visitor_stays_the_same_through_both_tokens_and_a_refresh(
    service: AuthService,
) -> None:
    await service.create_account(NAME, EMAIL, PASSWORD, UserRole.DEMO)
    tokens = await service.login(EMAIL, PASSWORD)

    renewed = await service.refresh(tokens.refresh_token)

    visitors = {
        (await service.get_login_for_token(token, token_type)).visitor_id
        for token, token_type in [
            (tokens.access_token, TokenType.ACCESS),
            (tokens.refresh_token, TokenType.REFRESH),
            (renewed.access_token, TokenType.ACCESS),
        ]
    }
    assert len(visitors) == 1
    assert None not in visitors


@pytest.mark.parametrize("role", [UserRole.USER, UserRole.ADMIN])
async def test_normal_account_has_one_history_and_no_visitor(
    service: AuthService, role: UserRole
) -> None:
    user = await service.create_account(NAME, EMAIL, PASSWORD, role)
    tokens = await service.login(EMAIL, PASSWORD)

    login = await service.get_login_for_token(tokens.access_token, TokenType.ACCESS)

    assert login == Login(user, None)
    assert "vis" not in jwt.decode(tokens.access_token, options={"verify_signature": False})


async def test_token_from_before_an_account_became_a_demo_account_is_refused(
    service: AuthService, read_logs: ReadLogs
) -> None:
    """Without a visitor its chats would be shared with everybody who has such a token."""
    user = await service.register(NAME, EMAIL, PASSWORD)
    tokens = await service.login(EMAIL, PASSWORD)

    user.role = UserRole.DEMO

    with pytest.raises(AuthenticationError):
        await service.get_login_for_token(tokens.access_token, TokenType.ACCESS)
    with pytest.raises(AuthenticationError):
        await service.refresh(tokens.refresh_token)
    assert read_logs()[-1]["reason"] == "demo_without_visitor"


async def test_demo_account_that_became_a_normal_one_gets_its_one_history(
    service: AuthService,
) -> None:
    user = await service.create_account(NAME, EMAIL, PASSWORD, UserRole.DEMO)
    tokens = await service.login(EMAIL, PASSWORD)

    user.role = UserRole.USER

    login = await service.get_login_for_token(tokens.access_token, TokenType.ACCESS)
    assert login == Login(user, None)
