"""Asking questions about documents: /api/v1/chat"""

from http import HTTPStatus

from fastapi import APIRouter

from app.api.dependencies import ChatServiceDep, ChatUser
from app.api.event_stream import EventStream
from app.api.v1.auth import errors
from app.schemas.chat import ChatDone, ChatRequest, ChatText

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
    - `done`: the IDs, if the answer was refused, and the cited sources
    - `error`: like every other error. The answer is incomplete and was not saved.
    """
    return EventStream(
        service.answer(user.id, request.question, request.session_id),
        names={ChatText: "text", ChatDone: "done"},
    )
