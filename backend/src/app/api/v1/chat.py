"""Asking questions, and reading old conversations: /api/v1/chat/..."""

from collections.abc import AsyncGenerator
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from app.api.dependencies import (
    ChatHistoryServiceDep,
    ChatLogin,
    ChatServiceDep,
    CurrentLogin,
    CurrentUser,
)
from app.api.event_stream import EventStream
from app.api.rate_limits import CHAT, GENERAL
from app.api.v1.auth import RATE_LIMITED, errors
from app.schemas.chat import (
    AgentDone,
    ChatAgentResponse,
    ChatDone,
    ChatHistoryResponse,
    ChatModelsResponse,
    ChatRequest,
    ChatSessionListResponse,
    ChatStep,
    ChatText,
)

router = APIRouter(prefix="/chat", tags=["chat"], responses=RATE_LIMITED)


@router.post(
    "",
    status_code=HTTPStatus.OK,
    dependencies=[Depends(CHAT)],  # before the user is loaded and anything is searched
    response_class=EventStream,
    responses=errors(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.CONFLICT,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.TOO_MANY_REQUESTS,
        HTTPStatus.BAD_GATEWAY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def ask(request: ChatRequest, login: ChatLogin, service: ChatServiceDep) -> EventStream:
    """Ask a question about your documents. The answer arrives as Server-Sent Events.

    - `text`: `{"text": "..."}`, the next piece of the answer
    - `done`: the IDs, if the answer was refused, the cited sources, the cost and the model
    - `error`: like every other error. The answer is incomplete and was not saved.

    `model` chooses who answers. If that model is switched off, is not offered to you or does
    not answer, you get an error (409, 502 or 503). No other model answers in its place.

    `"agent": true` lets the agent answer. It works in steps and may use tools: it can search
    your documents several times and summarize one. Then there are also these events:

    - `step`: a tool has finished: its name, whether it worked, one sentence about it, and
      the numbers of the sources it has read. Never what the model sent to the tool.

    The answer of the agent arrives in one `text` event, after the last step. A run can take
    up to a minute. `"web_search": true` also lets it search the public web once, with words
    from your question only. Both must be sent with each question that wants them. If the
    agent or the web search is switched off, or `model` is not the default, you get a 409.
    You never get an answer without the agent in its place.
    """
    events: AsyncGenerator[BaseModel]
    user = login.user
    # The ID of the user is the one of the login token, in both cases. So is the visitor:
    # the login of a demo account, which keeps its conversations apart from other logins.
    if request.agent:
        events = service.answer_with_agent(
            user.id,
            request.question,
            request.session_id,
            request.model,
            web_search=request.web_search,
            visitor_id=login.visitor_id,
        )
    else:
        events = service.answer(
            user.id,
            request.question,
            request.session_id,
            request.model,
            user.role,
            visitor_id=login.visitor_id,
        )
    return EventStream(
        events, names={ChatText: "text", ChatDone: "done", ChatStep: "step", AgentDone: "done"}
    )


@router.get("/models", dependencies=[Depends(GENERAL)], responses=errors(HTTPStatus.UNAUTHORIZED))
async def list_models(user: CurrentUser, service: ChatServiceDep) -> ChatModelsResponse:
    """Return the models you can choose for an answer, the default first.

    A model with `experimental: true` has not passed the quality gate. Only admins get it.
    """
    return ChatModelsResponse(items=service.models(user.role))


@router.get("/agent", dependencies=[Depends(GENERAL)], responses=errors(HTTPStatus.UNAUTHORIZED))
async def get_agent(user: CurrentUser, service: ChatServiceDep) -> ChatAgentResponse:
    """Say if a question can ask for the agent, and for the web search.

    Both are switched off by default. If they are on, they are still used only for a
    question that asks for them.
    """
    return service.agent_info()


def keep_private(response: Response) -> None:
    """Browsers and proxies may not keep a copy."""
    response.headers["Cache-Control"] = "private, no-store"


@router.get(
    "/sessions",
    dependencies=[Depends(GENERAL)],
    responses=errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def list_sessions(
    login: CurrentLogin,
    service: ChatHistoryServiceDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ChatSessionListResponse:
    """Return your conversations, the last used first.

    Send `next_cursor` as `cursor` to get the next page. It is null on the last one.
    A demo account is shared: there you get only the conversations of your own login.
    """
    keep_private(response)
    return await service.list_sessions(login.user.id, limit, cursor, visitor_id=login.visitor_id)


@router.get(
    "/sessions/{session_id}",
    dependencies=[Depends(GENERAL)],
    responses=errors(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY
    ),
)
async def get_session(
    session_id: UUID,
    login: CurrentLogin,
    service: ChatHistoryServiceDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: UUID | None = None,
) -> ChatHistoryResponse:
    """Return one conversation with its newest messages, the oldest of them first.

    Send `next_cursor` as `cursor` to get earlier messages.
    """
    keep_private(response)
    return await service.get_session(
        login.user.id, session_id, limit, cursor, visitor_id=login.visitor_id
    )
