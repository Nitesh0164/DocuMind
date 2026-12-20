"""The shape of documents as the API shows them."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models import ContentType, DocumentStatus


class DocumentResponse(BaseModel):
    """Leaves out the storage key and the hash: they are internal."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    type: ContentType
    size_bytes: int
    status: DocumentStatus
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse]
    next_cursor: str | None  # for the next, older page. None on the last one
    total: int  # all your documents, not only those of this page
