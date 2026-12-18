"""The shape of questions, and of the events of a streamed answer."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints

from app.models import ContentType, MessageRole

# As text, because a JSON number can lose digits. Without "f", a small one is "3.1E-7".
ExactDecimal = Annotated[
    Decimal, PlainSerializer(lambda value: f"{value:f}", return_type=str, when_used="json")
]


# Which model answers. "default" is the model of OPENAI_MODEL. "local" is the fine-tuned model
# on this computer. It exists for everybody if LOCAL_MODEL_ENABLED is on, and for admins only
# if LOCAL_MODEL_EXPERIMENTAL is on.
ModelChoice = Literal["default", "local"]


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
    model: ModelChoice = Field(
        default="default", description="See GET /chat/models for what can be chosen"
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
    # The model that wrote the answer. None if no model was asked: nothing was found.
    model: str | None = None


class ChatModel(BaseModel):
    """A model that the user can choose for an answer."""

    id: ModelChoice  # send this as "model" in a question
    name: str
    local: bool  # true if it runs on this computer and costs nothing
    # true if it has not passed the quality gate. Then only admins are offered it.
    experimental: bool = False


class ChatModelsResponse(BaseModel):
    items: list[ChatModel]  # the default first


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
    model: str | None = None  # of an answer, if a model was asked
    created_at: datetime


class ChatHistoryResponse(ChatSessionResponse):
    """A conversation with one page of its messages, the oldest of them first."""

    messages: list[MessageResponse]
    next_cursor: str | None  # for earlier messages. None if there are none
