"""Tests for the commands of the owner: python -m app.manage. Fakes stand in for the
services, so nothing here needs PostgreSQL or Redis."""

import io
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app import manage
from app.core.config import get_settings
from app.manage import InputError, Services, parse, read_password, run
from app.models import Document, User, UserRole
from app.services.auth import AuthService, EmailTakenError, UnknownAccountError
from app.services.documents import DocumentLimitError, DocumentService

EMAIL = "demo@example.com"
PASSWORD = "correct horse battery"  # noqa: S105 - made up


class FakeAccounts:
    def __init__(self) -> None:
        self.users: dict[str, User] = {}
        self.passwords: dict[str, str] = {}

    async def create_account(
        self, full_name: str, email: str, password: SecretStr, role: UserRole
    ) -> User:
        if email in self.users:
            raise EmailTakenError("This email is already registered")
        self.users[email] = User(
            id=uuid4(), full_name=full_name, email=email, role=role, is_active=True
        )
        self.passwords[email] = password.get_secret_value()
        return self.users[email]

    async def set_password(self, email: str, password: SecretStr) -> User:
        user = await self.find_account(email)
        self.passwords[email] = password.get_secret_value()
        return user

    async def set_active(self, email: str, *, active: bool) -> User:
        user = await self.find_account(email)
        user.is_active = active
        return user

    async def find_account(self, email: str) -> User:
        if email not in self.users:
            raise UnknownAccountError
        return self.users[email]


class FakeDocuments:
    def __init__(self) -> None:
        self.uploads: list[tuple[UUID, str, bytes]] = []
        self.full = False

    async def upload(
        self, owner_id: UUID, raw_filename: str, source: BinaryIO
    ) -> tuple[Document, bool]:
        if self.full:
            raise DocumentLimitError(50)
        content = source.read()
        is_new = (owner_id, raw_filename, content) not in self.uploads
        if is_new:
            self.uploads.append((owner_id, raw_filename, content))
        return Document(id=uuid4(), owner_id=owner_id, filename=raw_filename), is_new


class World:
    def __init__(self) -> None:
        self.accounts, self.documents = FakeAccounts(), FakeDocuments()
        self.services = Services(self.accounts, self.documents)
        self.passwords_asked = 0

    def password(self) -> SecretStr:
        self.passwords_asked += 1
        return SecretStr(PASSWORD)

    async def do(self, *arguments: str) -> str:
        return await run(parse(arguments), self.services, self.password)


@pytest.fixture
def world() -> World:
    return World()


@pytest.mark.parametrize("role", list(UserRole))
async def test_owner_makes_an_account_of_each_role(world: World, role: UserRole) -> None:
    said = await world.do(
        "create-account", "--email", "Demo@Example.com", "--name", " Demo  User ", "--role", role
    )

    user = world.accounts.users[EMAIL]  # saved in lowercase, like the form does it
    assert (user.full_name, user.role) == ("Demo User", role)
    assert world.accounts.passwords[EMAIL] == PASSWORD
    assert said == f"made the {role.value} account {EMAIL}"
    assert PASSWORD not in said


async def test_role_that_does_not_exist_is_refused_by_the_parser() -> None:
    with pytest.raises(SystemExit):
        parse(["create-account", "--email", EMAIL, "--name", "Demo", "--role", "owner"])


async def test_password_is_never_an_argument() -> None:
    with pytest.raises(SystemExit):
        parse(
            ["create-account", "--email", EMAIL, "--name", "D", "--role", "demo", "--password", "x"]
        )


@pytest.mark.parametrize(
    ("arguments", "problem"),
    [
        (("--email", "not-an-email", "--name", "Demo"), "This is not an email address."),
        (("--email", EMAIL, "--name", "12345"), "Use a name with letters"),
        (("--email", EMAIL, "--name", "x" * 101), "Use a name with letters"),
    ],
)
async def test_input_that_the_registration_form_would_refuse_is_refused_here_too(
    world: World, arguments: tuple[str, ...], problem: str
) -> None:
    with pytest.raises(InputError, match=problem):
        await world.do("create-account", *arguments, "--role", "demo")

    assert world.accounts.users == {}


@pytest.mark.parametrize("password", ["short", "x" * 129, ""])
async def test_password_must_follow_the_rules_of_the_form_and_is_not_repeated(
    world: World, password: str
) -> None:
    command = parse(["create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo"])

    with pytest.raises(InputError) as error:
        await run(command, world.services, lambda: SecretStr(password))

    assert str(error.value) == "Use a password of 9 to 128 characters."
    assert world.accounts.users == {}


async def test_second_account_for_an_email_is_refused(world: World) -> None:
    await world.do("create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo")

    with pytest.raises(InputError, match="has an account already"):
        await world.do("create-account", "--email", EMAIL, "--name", "Other", "--role", "admin")

    assert world.accounts.users[EMAIL].role is UserRole.DEMO


async def test_owner_changes_a_password_and_is_told_what_stays_valid(world: World) -> None:
    await world.do("create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo")
    command = parse(["set-password", "--email", EMAIL])

    said = await run(command, world.services, lambda: SecretStr("another long password"))

    assert world.accounts.passwords[EMAIL] == "another long password"
    assert "another long password" not in said
    assert "until their tokens" in said


async def test_owner_closes_and_opens_an_account(world: World) -> None:
    await world.do("create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo")

    closed = await world.do("set-active", "--email", EMAIL, "--active", "no")
    assert (closed, world.accounts.users[EMAIL].is_active) == (f"{EMAIL} is closed now", False)

    opened = await world.do("set-active", "--email", EMAIL, "--active", "yes")
    assert (opened, world.accounts.users[EMAIL].is_active) == (f"{EMAIL} is open now", True)
    assert world.passwords_asked == 1  # only when the account was made


@pytest.mark.parametrize(
    "arguments",
    [
        ("set-password", "--email", "nobody@example.com"),
        ("set-active", "--email", "nobody@example.com", "--active", "no"),
        ("seed", "--email", "nobody@example.com", "--folder", "SAMPLES"),
    ],
)
async def test_unknown_email_is_said_plainly(
    world: World, tmp_path: Path, arguments: tuple[str, ...]
) -> None:
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.7")
    arguments = tuple(str(tmp_path) if one == "SAMPLES" else one for one in arguments)

    with pytest.raises(InputError, match="No account has this email."):
        await world.do(*arguments)

    assert world.documents.uploads == []


async def test_seed_uploads_each_sample_once_for_the_account(world: World, tmp_path: Path) -> None:
    await world.do("create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo")
    (tmp_path / "b.pdf").write_bytes(b"%PDF-1.7 b")
    (tmp_path / "a.PDF").write_bytes(b"%PDF-1.7 a")
    (tmp_path / "notes.md").write_bytes(b"not a sample")
    (tmp_path / "folder.pdf").mkdir()

    first = await world.do("seed", "--email", EMAIL, "--folder", str(tmp_path))
    second = await world.do("seed", "--email", EMAIL, "--folder", str(tmp_path))

    owner = world.accounts.users[EMAIL].id
    assert world.documents.uploads == [
        (owner, "a.PDF", b"%PDF-1.7 a"),
        (owner, "b.pdf", b"%PDF-1.7 b"),
    ]
    assert first == "uploaded: a.PDF\nuploaded: b.pdf"
    assert second == "already there: a.PDF\nalready there: b.pdf"


@pytest.mark.parametrize("make", ["missing", "empty"])
async def test_seed_needs_a_folder_with_samples(world: World, tmp_path: Path, make: str) -> None:
    await world.do("create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo")
    folder = tmp_path / "samples"
    if make == "empty":
        folder.mkdir()

    with pytest.raises(InputError, match="no folder|has no PDF"):
        await world.do("seed", "--email", EMAIL, "--folder", str(folder))


async def test_seed_passes_on_what_the_service_refuses(world: World, tmp_path: Path) -> None:
    await world.do("create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo")
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.7")
    world.documents.full = True

    with pytest.raises(InputError, match="50"):
        await world.do("seed", "--email", EMAIL, "--folder", str(tmp_path))


# --- the password ---


class Keyboard(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_password_is_asked_twice_at_a_keyboard_and_not_shown() -> None:
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        return PASSWORD

    password = read_password(Keyboard(), ask)

    assert password.get_secret_value() == PASSWORD
    assert asked == ["Password: ", "Password again: "]
    assert PASSWORD not in repr(password)


def test_two_different_passwords_are_refused() -> None:
    answers = iter(["one long password", "another long password"])

    with pytest.raises(InputError, match="not the same"):
        read_password(Keyboard(), lambda _: next(answers))


@pytest.mark.parametrize("line_end", ["\n", "\r\n", ""])
def test_program_sends_the_password_as_one_line(line_end: str) -> None:
    password = read_password(io.StringIO(f" {PASSWORD} {line_end}more"), ask=pytest.fail)

    # Spaces belong to a password. Only the line end is taken off.
    expected = f" {PASSWORD} " if line_end else f" {PASSWORD} more"
    assert password.get_secret_value() == expected


# --- the whole program ---


class OpenedServices:
    """Stands in for open_services(): no PostgreSQL and no Redis."""

    def __init__(self, services: Services) -> None:
        self.services = services
        self.closed = False

    def __call__(self, settings: object) -> "OpenedServices":
        return self

    async def __aenter__(self) -> Services:
        return self.services

    async def __aexit__(self, *error: object) -> None:
        self.closed = True


async def test_program_prints_the_result_and_ends_with_0(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened = OpenedServices(world.services)
    monkeypatch.setattr(manage, "open_services", opened)
    monkeypatch.setattr(manage, "read_password", world.password)

    code = await manage.main_async(
        ["create-account", "--email", EMAIL, "--name", "Demo", "--role", "demo"]
    )

    printed = capsys.readouterr()
    assert (code, printed.out, printed.err) == (0, f"made the demo account {EMAIL}\n", "")
    assert opened.closed
    assert PASSWORD not in printed.out


async def test_program_says_what_is_wrong_and_ends_with_1(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened = OpenedServices(world.services)
    monkeypatch.setattr(manage, "open_services", opened)

    code = await manage.main_async(["set-password", "--email", "nobody@example.com"])

    printed = capsys.readouterr()
    assert (code, printed.out, printed.err) == (1, "", "No account has this email.\n")
    assert opened.closed


async def test_real_services_are_built_from_the_settings_and_closed_again() -> None:
    """Nothing connects until a command asks something, so this needs no server."""
    async with manage.open_services(get_settings()) as services:
        assert isinstance(services.accounts, AuthService)
        assert isinstance(services.documents, DocumentService)
