"""Commands for the owner of the server: accounts, and the sample documents of a demo.

    python -m app.manage create-account --email EMAIL --name NAME --role {user,admin,demo}
    python -m app.manage set-password --email EMAIL
    python -m app.manage set-active --email EMAIL --active {yes,no}
    python -m app.manage seed --email EMAIL --folder FOLDER

On a server where REGISTRATION_ENABLED is false, this is the only way to make an account.
A password is never an argument: arguments show in the process list and in the history of
the shell. It is asked for without showing it, or read as one line when a program sends it.
Nothing here prints or logs a password.
"""

import argparse
import asyncio
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from getpass import getpass
from pathlib import Path
from typing import BinaryIO, Protocol, TextIO
from uuid import UUID

from pydantic import SecretStr, TypeAdapter, ValidationError

from app.core.config import Settings, get_settings
from app.core.database import create_engine, create_session_factory
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.core.redis import create_redis
from app.core.threads import run_in_thread
from app.models import Document, User, UserRole
from app.repositories.user import UserRepository
from app.schemas.auth import Email, RegisterRequest
from app.services.auth import AuthService, EmailTakenError, UnknownAccountError
from app.services.documents import DocumentService
from app.services.job_queue import JobQueue
from app.storage.local import LocalStorage

_EMAIL: TypeAdapter[str] = TypeAdapter(Email)

SAMPLE_TYPES = (".pdf", ".png", ".jpg", ".jpeg", ".mp4")


class InputError(Exception):
    """What the owner typed cannot be used. The message is for the terminal."""


class Accounts(Protocol):
    """What the commands need of AuthService."""

    async def create_account(
        self, full_name: str, email: str, password: SecretStr, role: UserRole
    ) -> User: ...

    async def set_password(self, email: str, password: SecretStr) -> User: ...

    async def set_active(self, email: str, *, active: bool) -> User: ...

    async def find_account(self, email: str) -> User: ...


class Documents(Protocol):
    """What the commands need of DocumentService."""

    async def upload(
        self, owner_id: UUID, raw_filename: str, source: BinaryIO
    ) -> tuple[Document, bool]: ...


@dataclass(frozen=True)
class Services:
    accounts: Accounts
    documents: Documents


def read_password(stdin: TextIO = sys.stdin, ask: Callable[[str], str] = getpass) -> SecretStr:
    """At a keyboard: asked twice, and not shown. From a program: the first line."""
    if stdin.isatty():
        first = ask("Password: ")
        if first != ask("Password again: "):
            raise InputError("The two passwords are not the same.")
        return SecretStr(first)
    return SecretStr(stdin.readline().rstrip("\r\n"))


def check_password(password: SecretStr) -> SecretStr:
    """The rules of the registration form: 9 to 128 characters. Raises InputError,
    without the password."""
    try:
        RegisterRequest(full_name="Owner", email="owner@example.com", password=password)
    except ValidationError:
        raise InputError("Use a password of 9 to 128 characters.") from None
    return password


def check_email(email: str) -> str:
    try:
        return _EMAIL.validate_python(email)
    except ValidationError:
        raise InputError("This is not an email address.") from None


def check_name(name: str) -> str:
    try:
        return RegisterRequest(
            full_name=name, email="owner@example.com", password=SecretStr("x" * 9)
        ).full_name
    except ValidationError:
        raise InputError("Use a name with letters, of at most 100 characters.") from None


async def create_account(
    services: Services, *, email: str, name: str, role: UserRole, password: SecretStr
) -> str:
    try:
        user = await services.accounts.create_account(
            check_name(name), check_email(email), check_password(password), role
        )
    except EmailTakenError:
        raise InputError("This email has an account already.") from None
    return f"made the {user.role.value} account {user.email}"


async def set_password(services: Services, *, email: str, password: SecretStr) -> str:
    user = await services.accounts.set_password(check_email(email), check_password(password))
    return (
        f"changed the password of {user.email}. Logins from before work until their tokens"
        " expire. To end them now: set-active --active no, or change JWT_SECRET."
    )


async def set_active(services: Services, *, email: str, active: bool) -> str:
    user = await services.accounts.set_active(check_email(email), active=active)
    return f"{user.email} is {'open' if user.is_active else 'closed'} now"


async def seed(services: Services, *, email: str, folder: Path) -> str:
    """Give every sample file in the folder to the account, as an upload of its own.

    A file that the account has already is not uploaded again. The worker then reads the
    new ones, which costs a little at OpenAI: the same as any other upload.
    """
    files = await run_in_thread(sample_files, folder)
    user = await services.accounts.find_account(check_email(email))
    lines = []
    for path in files:
        file = await run_in_thread(path.open, "rb")
        try:
            _, is_new = await services.documents.upload(user.id, path.name, file)
        finally:
            await run_in_thread(file.close)
        lines.append(f"{'uploaded' if is_new else 'already there'}: {path.name}")
    return "\n".join(lines)


def sample_files(folder: Path) -> list[Path]:
    """The PDFs, images and videos directly in the folder, by name. Raises InputError."""
    if not folder.is_dir():
        raise InputError(f"There is no folder {folder}.")
    files = sorted(
        path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in SAMPLE_TYPES
    )
    if not files:
        raise InputError(f"The folder {folder} has no PDF, image or video.")
    return files


def parse(arguments: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.manage", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create-account", help="make an account")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True, help="the full name that the page shows")
    create.add_argument("--role", required=True, choices=[role.value for role in UserRole])

    password = commands.add_parser("set-password", help="give an account a new password")
    password.add_argument("--email", required=True)

    active = commands.add_parser("set-active", help="close an account, or open it again")
    active.add_argument("--email", required=True)
    active.add_argument("--active", required=True, choices=["yes", "no"])

    samples = commands.add_parser("seed", help="upload the sample files of a folder")
    samples.add_argument("--email", required=True)
    samples.add_argument("--folder", required=True, type=Path)
    return parser.parse_args(arguments)


async def run(
    command: argparse.Namespace, services: Services, password: Callable[[], SecretStr]
) -> str:
    """Do one command and return what to tell the owner. Raises InputError."""
    try:
        if command.command == "create-account":
            return await create_account(
                services,
                email=command.email,
                name=command.name,
                role=UserRole(command.role),
                password=password(),
            )
        if command.command == "set-password":
            # First: nobody should type a password for an account that does not exist.
            await services.accounts.find_account(check_email(command.email))
            return await set_password(services, email=command.email, password=password())
        if command.command == "set-active":
            return await set_active(services, email=command.email, active=command.active == "yes")
        return await seed(services, email=command.email, folder=command.folder)
    except UnknownAccountError:
        raise InputError("No account has this email.") from None
    except AppError as error:
        # For example the limit of documents, or a file that is no PDF. The message of
        # these errors is written for users, so it holds nothing internal.
        raise InputError(error.message) from None


@asynccontextmanager
async def open_services(settings: Settings) -> AsyncIterator[Services]:
    """The same parts as the API uses, for one command."""
    engine = create_engine(settings)
    redis = create_redis(settings)
    sessions = create_session_factory(engine)
    try:
        async with sessions() as session:
            yield Services(
                accounts=AuthService(UserRepository(session), session, settings),
                documents=DocumentService(
                    sessions, LocalStorage(settings.upload_dir), JobQueue(redis), settings
                ),
            )
    finally:
        await redis.aclose()
        await engine.dispose()


async def main_async(arguments: Sequence[str] | None = None) -> int:
    command = parse(arguments)
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        async with open_services(settings) as services:
            message = await run(command, services, read_password)
    except InputError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"{message}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
