"""The shape of questions, and of the events of a streamed answer."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints

from app.models import ContentType, MessageRole

# As text, because a JSON number can lose digits. Without "f", a small one is "3.1E-7".
ExactDecimal = Annotated[
    Decimal, PlainSerializer(lambda value: f"{value:f}", return_type=str, when_used="json")
]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # PostgreSQL cannot store the character \x00.
    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=2000, pattern=r"^[^\x00]*$"
        ),
    ]
    session_id: UUID | None = Field(
        default=None, description="Leave it out to start a new conversation"
    )


class ChatSource(BaseModel):
    """Where a cited passage comes from."""

    number: int  # as in the answer: 1 for [1]
    document_id: UUID
    chunk_id: UUID
    filename: str
    # Answers from before images existed were saved without a type. Those are all PDFs.
    type: ContentType = ContentType.PDF
    page: int | None  # PDFs only
    # Videos only. Answers from before videos existed were saved without them.
    start_seconds: float | None = None
    end_seconds: float | None = None


class ChatText(BaseModel):
    """Event "text": the next piece of the answer."""

    text: str


class ChatDone(BaseModel):
    """Event "done": the answer is complete and saved."""

    session_id: UUID
    message_id: UUID
    refused: bool  # true if the documents do not contain the answer
    sources: list[ChatSource]
    # What we recorded for this answer, including the search. None if it cannot be read.
    cost_usd: ExactDecimal | None = None
    cost_is_estimate: bool = False  # true if OpenAI did not tell us every part of it


class ChatSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime  # when the last question was answered


class ChatSessionListResponse(BaseModel):
    items: list[ChatSessionResponse]
    next_cursor: str | None  # for the next, older page. None on the last one


class MessageResponse(BaseModel):
    id: UUID
    role: MessageRole
    content: str
    sources: list[ChatSource]
    refused: bool
    created_at: datetime


class ChatHistoryResponse(ChatSessionResponse):
    """A conversation with one page of its messages, the oldest of them first."""

    messages: list[MessageResponse]
    next_cursor: str | None  # for earlier messages. None if there are none
