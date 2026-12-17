"""Uploaded files and the pieces (chunks) they are split into.

Deleting a row here does not delete its file or its ChromaDB vectors. Read
docs/data-lifecycle.md before writing any code that deletes users or documents.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin, IdMixin, TimestampMixin, enum_type


class ContentType(StrEnum):
    PDF = "pdf"
    IMAGE = "image"
    VIDEO = "video"


# What the worker can process. Videos follow in Phase 6.2, and wait until then.
PROCESSED_TYPES = (ContentType.PDF, ContentType.IMAGE)


class DocumentStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Document(IdMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        # The same user cannot upload the same file twice. Two users can.
        UniqueConstraint("owner_id", "file_hash"),
        # Each stored file belongs to one document, so it can be deleted with it.
        UniqueConstraint("storage_key"),
        CheckConstraint("size_bytes > 0", name="size_bytes_positive"),
        CheckConstraint("file_hash ~ '^[0-9a-f]{64}$'", name="file_hash_sha256"),
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        CheckConstraint(
            "(status = 'processing') = (claimed_until IS NOT NULL)"
            " AND (status NOT IN ('processing', 'ready') OR claim_id IS NOT NULL)",
            name="claimed_while_processing",
        ),
        # Serves "my documents, newest first".
        Index(None, "owner_id", "created_at"),
    )

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    type: Mapped[ContentType] = mapped_column(enum_type(ContentType, "type"))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    file_hash: Mapped[str] = mapped_column(String(64))  # SHA-256: equal files, equal hash
    storage_key: Mapped[str] = mapped_column(String(255))  # where the storage layer put it
    status: Mapped[DocumentStatus] = mapped_column(
        enum_type(DocumentStatus, "status"),
        default=DocumentStatus.QUEUED,
        server_default=DocumentStatus.QUEUED.value,
    )
    error_message: Mapped[str | None] = mapped_column(Text)  # set when status is "failed"
    # How often a worker has started on this document since it was last queued by its owner.
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    # Every attempt gets a new random ID. Only the worker that knows the current one may
    # change the document. Once "ready", it names the valid vectors in ChromaDB.
    claim_id: Mapped[UUID | None]
    # If the worker crashes, others may take over after this moment.
    claimed_until: Mapped[datetime | None]


class Chunk(IdMixin, CreatedAtMixin, Base):
    """Where one piece of text came from. The text itself is stored only in ChromaDB, under
    the same ID as here.

    There is no owner_id here: join `documents` and filter by its owner.
    """

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "position"),
        CheckConstraint("position >= 0", name="position_not_negative"),
        CheckConstraint("page >= 1", name="page_from_one"),
        CheckConstraint("token_count >= 0", name="token_count_not_negative"),
        # A time range has a start and an end, or is missing completely.
        CheckConstraint(
            "(start_seconds IS NULL) = (end_seconds IS NULL)", name="time_range_complete"
        ),
        CheckConstraint(
            "start_seconds >= 0 AND end_seconds >= start_seconds", name="time_range_order"
        ),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    position: Mapped[int]  # 0, 1, 2... within the document
    type: Mapped[ContentType] = mapped_column(enum_type(ContentType, "type"))
    page: Mapped[int | None]  # PDFs only
    start_seconds: Mapped[float | None]  # videos only
    end_seconds: Mapped[float | None]
    token_count: Mapped[int]


class MediaText(IdMixin, CreatedAtMixin, Base):
    """A text that an AI model has written about an image, and that we have paid for.

    It is saved the moment it arrives. If the worker crashes after that, the next attempt
    finds it here and does not buy it again.

    There is no owner_id here: join `documents` and filter by its owner.
    """

    __tablename__ = "media_texts"
    __table_args__ = (
        # The same question to the same model has one answer. Another wording is another
        # question, so a new version of the prompt does not get the old text.
        UniqueConstraint("document_id", "input_hash", "model", "prompt"),
        CheckConstraint("input_hash ~ '^[0-9a-f]{64}$'", name="input_hash_sha256"),
        CheckConstraint("content <> ''", name="content_not_empty"),
    )

    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    input_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 of what the model got
    model: Mapped[str] = mapped_column(String(100))
    prompt: Mapped[str] = mapped_column(String(100))  # name and version: "describe_image@1"
    content: Mapped[str] = mapped_column(Text)
