"""Asking questions, and reading old conversations: /api/v1/chat/..."""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from app.api.dependencies import ChatHistoryServiceDep, ChatServiceDep, ChatUser, CurrentUser
from app.api.event_stream import EventStream
from app.api.v1.auth import errors
from app.schemas.chat import (
    ChatDone,
    ChatHistoryResponse,
    ChatRequest,
    ChatSessionListResponse,
    ChatText,
)

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post(
    "",
    status_code=HTTPStatus.OK,
    response_class=EventStream,
    responses=errors(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def ask(request: ChatRequest, user: ChatUser, service: ChatServiceDep) -> EventStream:
    """Ask a question about your documents. The answer arrives as Server-Sent Events.

    - `text`: `{"text": "..."}`, the next piece of the answer
    - `done`: the IDs, if the answer was refused, the cited sources, and the cost
    - `error`: like every other error. The answer is incomplete and was not saved.
    """
    return EventStream(
        service.answer(user.id, request.question, request.session_id),
        names={ChatText: "text", ChatDone: "done"},
    )


def keep_private(response: Response) -> None:
    """Browsers and proxies may not keep a copy."""
    response.headers["Cache-Control"] = "private, no-store"


@router.get("/sessions", responses=errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY))
async def list_sessions(
    user: CurrentUser,
    service: ChatHistoryServiceDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ChatSessionListResponse:
    """Return your conversations, the last used first.

    Send `next_cursor` as `cursor` to get the next page. It is null on the last one.
    """
    keep_private(response)
    return await service.list_sessions(user.id, limit, cursor)


@router.get(
    "/sessions/{session_id}",
    responses=errors(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY
    ),
)
async def get_session(
    session_id: UUID,
    user: CurrentUser,
    service: ChatHistoryServiceDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
) -> ChatHistoryResponse:
    """Return one conversation with its newest messages, the oldest of them first.

    Send `next_cursor` as `cursor` to get earlier messages.
    """
    keep_private(response)
    return await service.get_session(user.id, session_id, limit, cursor)
