"""Uploading documents, following their status and deleting them: /api/v1/documents/..."""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.dependencies import (
    CurrentUser,
    DocumentServiceDep,
    FullUploadingUser,
    FullUser,
)
from app.api.rate_limits import DOCUMENT_DELETE, GENERAL, UPLOAD
from app.api.uploads import UPLOAD_BODY, receive_file
from app.api.v1.auth import RATE_LIMITED, errors
from app.models import Document
from app.schemas.document import DocumentListResponse, DocumentResponse

# For files of a user.
_PRIVATE_FILE = {
    # The next user of the same browser must not find it in the browser's cache.
    "Cache-Control": "private, no-store",
    # Whatever the bytes look like, the browser may only treat them as the type we say.
    "X-Content-Type-Options": "nosniff",
}

router = APIRouter(prefix="/documents", tags=["documents"], responses=RATE_LIMITED)


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    dependencies=[Depends(UPLOAD)],  # before the file is received
    response_model=DocumentResponse,
    openapi_extra=UPLOAD_BODY,
    responses={
        200: {"model": DocumentResponse, "description": "You have already uploaded this file"},
        **errors(
            HTTPStatus.UNAUTHORIZED,
            HTTPStatus.FORBIDDEN,
            HTTPStatus.REQUEST_TIMEOUT,
            HTTPStatus.CONFLICT,
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            HTTPStatus.SERVICE_UNAVAILABLE,
        ),
    },
)
async def upload_document(
    user: FullUploadingUser, request: Request, response: Response, service: DocumentServiceDep
) -> Document:
    """Upload a PDF, PNG, JPG or MP4 in the form field "file".

    You get a 409 with the code `document_limit_reached` if you have as many documents as
    one user may have. A file that you have uploaded before is still answered with 200.
    A demo account gets a 403 with the code `demo_read_only`.
    """
    async with receive_file(request) as file:
        document, is_new = await service.upload(user.id, file.filename or "", file.file)
    if not is_new:
        response.status_code = HTTPStatus.OK
    return document


@router.get(
    "",
    dependencies=[Depends(GENERAL)],
    responses=errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_ENTITY),
)
async def list_documents(
    user: CurrentUser,
    service: DocumentServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> DocumentListResponse:
    """Return your documents, newest first, one page at a time.

    Send `next_cursor` as `cursor` to get the next page. It is null on the last one.
    `total` counts all your documents.
    """
    return await service.list_newest(user.id, limit, cursor)


@router.get(
    "/{document_id}",
    dependencies=[Depends(GENERAL)],
    response_model=DocumentResponse,
    responses=errors(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY
    ),
)
async def get_document(
    document_id: UUID, user: CurrentUser, service: DocumentServiceDep
) -> Document:
    return await service.get(user.id, document_id)


@router.delete(
    "/{document_id}",
    status_code=HTTPStatus.NO_CONTENT,
    dependencies=[Depends(DOCUMENT_DELETE)],
    response_class=Response,
    responses=errors(
        HTTPStatus.UNAUTHORIZED,
        HTTPStatus.FORBIDDEN,
        HTTPStatus.NOT_FOUND,
        HTTPStatus.UNPROCESSABLE_ENTITY,
        HTTPStatus.SERVICE_UNAVAILABLE,
    ),
)
async def delete_document(
    document_id: UUID, user: FullUser, service: DocumentServiceDep
) -> Response:
    """Delete one of your documents. This cannot be undone.

    It is gone from your list, from search, chat and summaries at once. Its file and its
    search data are erased from the server shortly afterwards. Answers in your chats stay
    as they are, with the sources that they name.

    You get a 404 if the document is not yours, or deleted already. A demo account gets
    a 403 with the code `demo_read_only`.
    """
    await service.delete(user.id, document_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get(
    "/{document_id}/thumbnail",
    dependencies=[Depends(GENERAL)],
    response_class=Response,
    responses={
        200: {"content": {"image/jpeg": {}}, "description": "A small copy of your image"},
        **errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    },
)
async def get_thumbnail(
    document_id: UUID, user: CurrentUser, service: DocumentServiceDep
) -> Response:
    """Return the preview of an uploaded PNG or JPG, once it has been processed."""
    return Response(
        await service.read_thumbnail(user.id, document_id),
        media_type="image/jpeg",
        headers=_PRIVATE_FILE,
    )


@router.get(
    "/{document_id}/video",
    dependencies=[Depends(GENERAL)],
    response_class=Response,
    responses={
        200: {"content": {"video/mp4": {}}, "description": "Your video"},
        **errors(HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY),
    },
)
async def get_video(document_id: UUID, user: CurrentUser, service: DocumentServiceDep) -> Response:
    """Return an uploaded MP4, once it has been processed."""
    return Response(
        await service.read_video(user.id, document_id),
        media_type="video/mp4",
        headers=_PRIVATE_FILE,
    )
