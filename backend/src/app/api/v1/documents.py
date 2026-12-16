"""Uploading documents and following their status: /api/v1/documents/..."""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Request, Response

from app.api.dependencies import CurrentUser, DocumentServiceDep, UploadingUser
from app.api.uploads import UPLOAD_BODY, receive_file
from app.api.v1.auth import errors
from app.models import Document
from app.schemas.document import DocumentListResponse, DocumentResponse

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post(
    "",
    status_code=HTTPStatus.CREATED,
    response_model=DocumentResponse,
    openapi_extra=UPLOAD_BODY,
    responses={
        200: {"model": DocumentResponse, "description": "You have already uploaded this file"},
        **errors(
            HTTPStatus.UNAUTHORIZED,
            HTTPStatus.REQUEST_TIMEOUT,
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            HTTPStatus.UNPROCESSABLE_ENTITY,
            HTTPStatus.SERVICE_UNAVAILABLE,
        ),
    },
)
async def upload_document(
    user: UploadingUser, request: Request, response: Response, service: DocumentServiceDep
) -> Document:
    """Upload a PDF, PNG, JPG or MP4 in the form field "file"."""
    async with receive_file(request) as file:
        document, is_new = await service.upload(user.id, file.filename or "", file.file)
    if not is_new:
        response.status_code = HTTPStatus.OK
    return document


@router.get("", responses=errors(HTTPStatus.UNAUTHORIZED))
async def list_documents(user: CurrentUser, service: DocumentServiceDep) -> DocumentListResponse:
    """Return your documents, newest first, at most 100."""
    documents = await service.list_newest(user.id)
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(document) for document in documents]
    )


@router.get(
    "/{document_id}",
    response_model=DocumentResponse,
    responses=errors(
        HTTPStatus.UNAUTHORIZED, HTTPStatus.NOT_FOUND, HTTPStatus.UNPROCESSABLE_ENTITY
    ),
)
async def get_document(
    document_id: UUID, user: CurrentUser, service: DocumentServiceDep
) -> Document:
    return await service.get(user.id, document_id)
