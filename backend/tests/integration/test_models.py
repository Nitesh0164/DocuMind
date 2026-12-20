"""The database enforces our rules, even if the application forgets to."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, TypeVar
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Base,
    ChatSession,
    Chunk,
    ContentType,
    Document,
    DocumentStatus,
    Message,
    MessageRole,
    UsageLog,
    User,
    UserRole,
)

pytestmark = pytest.mark.integration

Row = TypeVar("Row", bound=Base)


async def save(session: AsyncSession, row: Row) -> Row:
    session.add(row)
    await session.flush()  # sends the INSERT now, without committing
    return row


async def assert_refused(session: AsyncSession, row: Base, rule: str) -> None:
    """Expect the database to refuse this row because of the named rule."""
    with pytest.raises(IntegrityError, match=rule):
        async with session.begin_nested():  # a savepoint, so the test can go on
            session.add(row)


async def count(session: AsyncSession, model: type[Base]) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


def make_user(email: str = "a@example.com") -> User:
    return User(email=email, password_hash="not-a-real-hash")  # noqa: S106


def make_document(owner_id: UUID, **changes: Any) -> Document:  # noqa: ANN401
    values = {
        "filename": "report.pdf",
        "type": ContentType.PDF,
        "size_bytes": 1000,
        "file_hash": "a" * 64,
        "storage_key": uuid4().hex,
    }
    return Document(owner_id=owner_id, **(values | changes))


def make_chunk(document_id: UUID, **changes: Any) -> Chunk:  # noqa: ANN401
    values = {"position": 0, "type": ContentType.PDF, "page": 1, "token_count": 10}
    return Chunk(document_id=document_id, **(values | changes))


def make_usage(user_id: UUID | None, **changes: Any) -> UsageLog:  # noqa: ANN401
    values = {
        "operation": "chat",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "input_tokens": 10,
        "output_tokens": 5,
        "cost_usd": Decimal("0.001"),
        "latency_ms": 300,
    }
    return UsageLog(user_id=user_id, **(values | changes))


async def test_defaults_are_filled_in(db_session: AsyncSession) -> None:
    user = await save(db_session, make_user())
    document = await save(db_session, make_document(user.id))

    assert user.role is UserRole.USER
    assert user.is_active is True
    assert user.created_at.tzinfo is not None
    assert document.status is DocumentStatus.QUEUED
    assert document.error_message is None


async def test_updated_at_changes_and_can_be_read_at_once(db_session: AsyncSession) -> None:
    user = make_user()
    user.updated_at = datetime(2020, 1, 1, tzinfo=UTC)
    await save(db_session, user)

    user.email = "b@example.com"
    await db_session.flush()

    assert user.updated_at.year > 2020


async def test_email_is_unique_and_lowercase(db_session: AsyncSession) -> None:
    await save(db_session, make_user("a@example.com"))

    await assert_refused(db_session, make_user("a@example.com"), "uq_users_email")
    await assert_refused(db_session, make_user("A@example.com"), "ck_users_email_lowercase")


def google_user(email: str, google_sub: str | None, password_hash: str | None = None) -> User:
    return User(email=email, google_sub=google_sub, password_hash=password_hash)


async def test_account_may_have_a_password_or_a_google_account_or_both(
    db_session: AsyncSession,
) -> None:
    with_password = await save(db_session, make_user("password@example.com"))
    with_google = await save(db_session, google_user("google@example.com", "111"))
    with_both = await save(db_session, google_user("both@example.com", "222", "hash"))

    assert (with_password.password_hash, with_password.google_sub) == ("not-a-real-hash", None)
    assert (with_google.password_hash, with_google.google_sub) == (None, "111")
    assert (with_both.password_hash, with_both.google_sub) == ("hash", "222")
    # An account that is made with Google is a normal, active user like any other.
    assert (with_google.role, with_google.is_active) == (UserRole.USER, True)


async def test_account_without_any_way_to_log_in_is_refused(db_session: AsyncSession) -> None:
    nobody = google_user("nobody@example.com", None)

    await assert_refused(db_session, nobody, "ck_users_has_login_method")
    await assert_refused(
        db_session, google_user("empty@example.com", ""), "ck_users_google_sub_not_empty"
    )


async def test_one_google_account_is_one_account_here(db_session: AsyncSession) -> None:
    await save(db_session, google_user("first@example.com", "111"))

    # The same Google account under another email: Google lets people change their email.
    await assert_refused(
        db_session, google_user("second@example.com", "111"), "uq_users_google_sub"
    )
    # The same email under another Google account: an email is still one account.
    await assert_refused(db_session, google_user("first@example.com", "999"), "uq_users_email")
    # Many accounts have no Google account at all. That is no conflict.
    await save(db_session, make_user("a@example.com"))
    await save(db_session, make_user("b@example.com"))
    assert await count(db_session, User) == 3


async def test_removing_the_last_way_to_log_in_is_refused(db_session: AsyncSession) -> None:
    user = await save(db_session, google_user("google@example.com", "111"))

    with pytest.raises(IntegrityError, match="ck_users_has_login_method"):
        async with db_session.begin_nested():
            user.google_sub = None
            await db_session.flush()


async def test_same_file_is_refused_for_one_user_but_allowed_for_another(
    db_session: AsyncSession,
) -> None:
    first = await save(db_session, make_user("a@example.com"))
    second = await save(db_session, make_user("b@example.com"))
    await save(db_session, make_document(first.id))

    await assert_refused(db_session, make_document(first.id), "uq_documents_owner_id_file_hash")
    await save(db_session, make_document(second.id))


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        ({"size_bytes": 0}, "ck_documents_size_bytes_positive"),
        ({"file_hash": "A" * 64}, "ck_documents_file_hash_sha256"),
        ({"file_hash": "abc"}, "ck_documents_file_hash_sha256"),
    ],
)
async def test_bad_document_is_refused(
    db_session: AsyncSession, changes: dict[str, Any], rule: str
) -> None:
    user = await save(db_session, make_user())

    await assert_refused(db_session, make_document(user.id, **changes), rule)


async def test_two_documents_cannot_share_a_stored_file(db_session: AsyncSession) -> None:
    user = await save(db_session, make_user())
    await save(db_session, make_document(user.id, storage_key="k"))

    other = make_document(user.id, storage_key="k", file_hash="b" * 64)
    await assert_refused(db_session, other, "uq_documents_storage_key")


@pytest.mark.parametrize(
    ("changes", "rule"),
    [
        ({"position": -1}, "ck_chunks_position_not_negative"),
        ({"page": 0}, "ck_chunks_page_from_one"),
        ({"token_count": -1}, "ck_chunks_token_count_not_negative"),
        ({"start_seconds": 1.0}, "ck_chunks_time_range_complete"),
        ({"start_seconds": 5.0, "end_seconds": 1.0}, "ck_chunks_time_range_order"),
        ({"start_seconds": -1.0, "end_seconds": 1.0}, "ck_chunks_time_range_order"),
    ],
)
async def test_bad_chunk_is_refused(
    db_session: AsyncSession, changes: dict[str, Any], rule: str
) -> None:
    user = await save(db_session, make_user())
    document = await save(db_session, make_document(user.id))

    await assert_refused(db_session, make_chunk(document.id, **changes), rule)


async def test_chunk_position_is_unique_within_a_document(db_session: AsyncSession) -> None:
    user = await save(db_session, make_user())
    document = await save(db_session, make_document(user.id))
    await save(db_session, make_chunk(document.id))

    await assert_refused(db_session, make_chunk(document.id), "uq_chunks_document_id_position")


@pytest.mark.parametrize("column", ["input_tokens", "output_tokens", "cost_usd", "latency_ms"])
async def test_negative_usage_is_refused(db_session: AsyncSession, column: str) -> None:
    rule = f"ck_usage_logs_{column}_not_negative"
    await assert_refused(db_session, make_usage(None, **{column: -1}), rule)


@pytest.mark.parametrize(
    ("statement", "rule"),
    [
        ("UPDATE users SET role = 'owner'", "ck_users_role"),
        ("UPDATE documents SET status = 'lost'", "ck_documents_status"),
        ("UPDATE documents SET type = 'audio'", "ck_documents_type"),
        ("UPDATE chunks SET type = 'audio'", "ck_chunks_type"),
        ("UPDATE messages SET role = 'system'", "ck_messages_role"),
    ],
)
async def test_unknown_values_are_refused(
    db_session: AsyncSession, statement: str, rule: str
) -> None:
    """Uses plain SQL, because Python's enums would already refuse these values."""
    user = await save(db_session, make_user())
    document = await save(db_session, make_document(user.id))
    await save(db_session, make_chunk(document.id))
    chat = await save(db_session, ChatSession(user_id=user.id, title="t"))
    await save(db_session, Message(session_id=chat.id, role=MessageRole.USER, content="c"))

    with pytest.raises(IntegrityError, match=rule):
        await db_session.execute(text(statement))


async def test_tiny_costs_are_exact(db_session: AsyncSession) -> None:
    for _ in range(10):
        await save(db_session, make_usage(None, cost_usd=Decimal("0.00000002")))

    assert await db_session.scalar(select(func.sum(UsageLog.cost_usd))) == Decimal("0.00000020")


async def test_messages_keep_their_order_within_one_transaction(db_session: AsyncSession) -> None:
    user = await save(db_session, make_user())
    chat = await save(db_session, ChatSession(user_id=user.id, title="t"))
    contents = [str(number) for number in range(50)]
    db_session.add_all(
        Message(session_id=chat.id, role=MessageRole.USER, content=content) for content in contents
    )
    await db_session.flush()

    rows = (await db_session.scalars(select(Message).order_by(Message.sequence))).all()

    assert [row.content for row in rows] == contents
    assert len({row.created_at for row in rows}) == 1  # why created_at cannot be used
    assert rows[0].sources == []


async def test_deleting_a_user_removes_their_data_but_keeps_usage(
    db_session: AsyncSession,
) -> None:
    leaving = await save(db_session, make_user("leaving@example.com"))
    staying = await save(db_session, make_user("staying@example.com"))
    for user in (leaving, staying):
        document = await save(db_session, make_document(user.id))
        await save(db_session, make_chunk(document.id))
        chat = await save(db_session, ChatSession(user_id=user.id, title="t"))
        await save(db_session, Message(session_id=chat.id, role=MessageRole.USER, content="c"))
        await save(db_session, make_usage(user.id))

    await db_session.execute(delete(User).where(User.id == leaving.id))

    for model in (User, Document, Chunk, ChatSession, Message):
        assert await count(db_session, model) == 1, model.__name__
    owners = (await db_session.scalars(select(UsageLog.user_id))).all()
    assert len(owners) == 2
    assert set(owners) == {None, staying.id}


async def test_deleting_a_document_keeps_old_citations(db_session: AsyncSession) -> None:
    user = await save(db_session, make_user())
    document = await save(db_session, make_document(user.id))
    await save(db_session, make_chunk(document.id))
    chat = await save(db_session, ChatSession(user_id=user.id, title="t"))
    sources = [{"doc_id": str(document.id), "filename": "report.pdf", "page": 3}]
    answer = Message(session_id=chat.id, role=MessageRole.ASSISTANT, content="42", sources=sources)
    await save(db_session, answer)

    await db_session.execute(delete(Document).where(Document.id == document.id))

    assert await count(db_session, Chunk) == 0
    await db_session.refresh(answer)
    assert answer.sources == sources
