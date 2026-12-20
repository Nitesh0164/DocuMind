"""What the admin page is shown. Numbers and account data, and nothing that a user wrote.

Not in here, on purpose: password hashes, tokens, file names, the content of documents,
questions and answers.
"""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models import ContentType, DeletionStatus, DocumentStatus, UserRole
from app.schemas.chat import ExactDecimal


class AdminCosts(BaseModel):
    """Costs in US dollars, as DocuMind recorded them from the used tokens and list prices."""

    model_config = ConfigDict(from_attributes=True)

    # Known exactly: the provider said what each of these calls used.
    recorded_usd: ExactDecimal
    # An upper limit, for calls that still run or never said what they used. Not included
    # in `recorded_usd`: add both for the most that may have been spent.
    estimated_usd: ExactDecimal
    model_calls: int  # calls of a model, paid or free. Without answers from the cache
    estimated_calls: int  # those of them whose cost is an estimate
    cache_hits: int  # answers that came from the cache. Each cost nothing


class AdminDailyCosts(AdminCosts):
    day: date  # a day in UTC, like the daily budget of a user


class AdminDailyCostsResponse(BaseModel):
    days: list[AdminDailyCosts]  # the newest first, and every day is there


class AdminStatusGroup(BaseModel):
    status: DocumentStatus
    documents: int
    size_bytes: int


class AdminTypeGroup(BaseModel):
    type: ContentType
    documents: int
    size_bytes: int


class AdminSummaryResponse(BaseModel):
    users: int
    documents: int
    storage_bytes: int  # of the uploaded files. Thumbnails and vectors are not counted
    by_status: list[AdminStatusGroup]  # every status, also with 0 documents
    by_type: list[AdminTypeGroup]  # every type, also with 0 documents
    costs: AdminCosts  # of all time


class AdminUserResponse(BaseModel):
    """Lists its fields one by one, so the password hash can never slip in."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    full_name: str | None
    role: UserRole
    is_active: bool
    created_at: datetime
    documents: int
    storage_bytes: int
    recorded_usd: ExactDecimal
    estimated_usd: ExactDecimal


class AdminUserListResponse(BaseModel):
    items: list[AdminUserResponse]
    next_cursor: str | None  # for the next, older page. None on the last one
    total: int


class AdminDocumentResponse(BaseModel):
    """Without the file name: a name can say what is in the file."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    owner_email: str
    type: ContentType
    size_bytes: int
    status: DocumentStatus
    created_at: datetime


class AdminDocumentListResponse(BaseModel):
    items: list[AdminDocumentResponse]
    next_cursor: str | None
    total: int


class AdminCleanupCounts(BaseModel):
    """Deleted documents, by what is known about their files and vectors."""

    pending: int  # not removed yet. Also files of uploads that are running or have died
    confirming: int  # removed, and waiting for the first later look
    verified: int  # removed, and found empty at a later look. Still looked at sometimes
    failed: int  # given up after too many attempts: somebody has to look at it


class AdminCleanupResponse(BaseModel):
    """Without the storage key and without anything that the user wrote."""

    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    owner_id: UUID  # the account may be deleted by now, so there is no email here
    status: DeletionStatus
    attempts: int  # since the last progress
    last_error: str | None  # a short code such as "vectors_unavailable"
    created_at: datetime  # when the document was deleted
    updated_at: datetime
    next_attempt_at: datetime


class AdminCleanupListResponse(BaseModel):
    counts: AdminCleanupCounts
    items: list[AdminCleanupResponse]  # not the verified ones. Failed first, then oldest
