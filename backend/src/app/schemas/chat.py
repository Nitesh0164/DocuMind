"""The shape of questions, and of the events of a streamed answer."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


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
    page: int | None


class ChatText(BaseModel):
    """Event "text": the next piece of the answer."""

    text: str


class ChatDone(BaseModel):
    """Event "done": the answer is complete and saved."""

    session_id: UUID
    message_id: UUID
    refused: bool  # true if the documents do not contain the answer
    sources: list[ChatSource]
