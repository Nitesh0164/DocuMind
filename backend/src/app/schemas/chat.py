"""The shape of questions, and of the events of a streamed answer."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictBool,
    StringConstraints,
    model_validator,
)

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
    # StrictBool: only the JSON value true switches these on. Not "true", 1 or "yes".
    agent: StrictBool = Field(
        default=False,
        description="true: the agent answers, and may use tools on the way. See GET /chat/agent",
    )
    web_search: StrictBool = Field(
        default=False,
        description="true: for this question, the agent may search the public web once."
        ' Needs "agent": true',
    )

    @model_validator(mode="after")
    def web_search_needs_the_agent(self) -> Self:
        if self.web_search and not self.agent:
            raise ValueError('"web_search" needs "agent": true')
        return self


class ChatSource(BaseModel):
    """Where a cited passage comes from."""

    # Answers from before the agent were saved without a kind. Those are all passages.
    kind: Literal["passage"] = "passage"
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


class SummarySource(BaseModel):
    """A cited summary of a whole document. Only the agent writes one."""

    kind: Literal["summary"]
    number: int
    document_id: UUID
    filename: str
    type: ContentType


class WebSource(BaseModel):
    """A cited page from the public web. Only the agent finds one, if the user allowed it."""

    kind: Literal["web"]
    number: int
    # A link that the user can click, so nothing but http and https: never "javascript:".
    url: Annotated[str, StringConstraints(pattern=r"^https?://", max_length=2000)]
    title: str


# The kind says which of the three it is.
AnySource = ChatSource | SummarySource | WebSource


class ChatText(BaseModel):
    """Event "text": the next piece of the answer."""

    text: str


class ChatStep(BaseModel):
    """Event "step": the agent has used a tool. Sent as soon as the tool has finished.

    It says what happened, never what the model wrote: no arguments of the tool, no text
    from a document or a web page, and no thoughts of the model.
    """

    number: int  # from 1
    # "search_documents", "summarize_document", "web_search", or "unknown" for anything else
    tool: str
    ok: bool  # false if the tool was refused or has failed. The answer can still follow
    note: str  # one sentence from the server about what happened
    sources: list[int]  # the numbers of the sources that this step has read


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
    # true: the end of the answer named no source and was removed. It may be incomplete
    text_removed: bool = False
    # true: you asked the same question about the same documents within the last hour, and
    # this is that answer again. No model was asked, so it cost nothing.
    cached: bool = False


class AgentDone(BaseModel):
    """Event "done" of an answer of the agent. Like ChatDone, with sources of any kind."""

    session_id: UUID
    message_id: UUID
    refused: bool  # true if nothing that the agent read contains the answer
    sources: list[AnySource]
    # What we recorded for this answer, with every step. None if it cannot be read.
    cost_usd: ExactDecimal | None = None
    # true if OpenAI did not tell us every part of it, for example after a step was given up
    cost_is_estimate: bool = False
    model: str | None = None
    # true: the answer is a report in Markdown, written by the server from checked findings
    report: bool = False
    # true: the end of the answer named no source and was removed. It may be incomplete
    text_removed: bool = False


class ChatModel(BaseModel):
    """A model that the user can choose for an answer."""

    id: ModelChoice  # send this as "model" in a question
    name: str
    local: bool  # true if it runs on this computer and costs nothing
    # true if it has not passed the quality gate. Then only admins are offered it.
    experimental: bool = False


class ChatModelsResponse(BaseModel):
    items: list[ChatModel]  # the default first


class ChatAgentResponse(BaseModel):
    """What the agent can do on this server. Both are switched off unless .env says so."""

    available: bool  # false: a question with "agent": true is refused
    web_search: bool  # false: a question with "web_search": true is refused
    model: str | None  # the model that the agent asks. None if it is not available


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
    sources: list[AnySource]
    refused: bool
    model: str | None = None  # of an answer, if a model was asked
    # The tools that the agent used. None if the agent did not write this message.
    steps: list[ChatStep] | None = None
    # true: `content` is a report in Markdown. Its text holds no link, image or HTML that
    # the model wrote, so it can be shown as Markdown and saved as a .md file.
    report: bool = False
    # true: text without a source was removed from the end of this answer when it was written
    text_removed: bool = False
    # Cited documents that the user has deleted since. The answer and its sources stay as
    # they were written, but nothing of these documents can be opened any more.
    deleted_documents: list[UUID] = []
    created_at: datetime


class ChatHistoryResponse(ChatSessionResponse):
    """A conversation with one page of its messages, the oldest of them first."""

    messages: list[MessageResponse]
    next_cursor: str | None  # for earlier messages. None if there are none
