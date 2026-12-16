"""Reads one uploaded file from a request.

FastAPI's own `UploadFile` parameter is not used: it would read the whole body before the
login is checked.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, asynccontextmanager
from http import HTTPStatus
from typing import Any

from fastapi import Request
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from app.core.exceptions import AppError

UPLOAD_TIMEOUT_SECONDS = 300
# What the form adds around the file: its boundary lines and the headers of the part.
FORM_OVERHEAD_BYTES = 64 * 1024

# Describes the body in the API docs, because the route has no parameter for it.
UPLOAD_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {"file": {"type": "string", "format": "binary"}},
                }
            }
        },
    }
}


class InvalidUploadError(AppError):
    status_code = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_upload"


class UploadTimeoutError(AppError):
    status_code = HTTPStatus.REQUEST_TIMEOUT
    code = "upload_timeout"


class UploadInterruptedError(AppError):
    """The client has gone, so nobody reads this answer. It keeps the log tidy."""

    code = "upload_interrupted"


class _CompleteFormParser(MultiPartParser):
    """Remembers if the end of the form has arrived."""

    is_complete = False

    def on_end(self) -> None:
        self.is_complete = True


async def _parse_form(request: Request) -> FormData:
    """Read a form with exactly one file and nothing else.

    request.form() would accept a form that was cut off, and forget to close its temporary
    file. Here that is an error, and after an error the parser closes all its files.
    """

    async def body() -> AsyncGenerator[bytes, None]:
        async for chunk in request.stream():
            yield chunk
        if not parser.is_complete:
            raise MultiPartException("The end of the form is missing")

    async with aclosing(body()) as stream:
        parser = _CompleteFormParser(request.headers, stream, max_files=1, max_fields=0)
        return await parser.parse()


@asynccontextmanager
async def receive_file(
    request: Request, *, timeout_seconds: float = UPLOAD_TIMEOUT_SECONDS
) -> AsyncIterator[UploadFile]:
    """Yield the only file of the form. Its temporary copy is deleted at the end."""
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "multipart/form-data":
        raise InvalidUploadError("Send the file as multipart/form-data")
    try:
        async with asyncio.timeout(timeout_seconds):
            form = await _parse_form(request)
    except TimeoutError:
        raise UploadTimeoutError("The upload took too long") from None
    except ClientDisconnect:
        raise UploadInterruptedError("The upload was interrupted") from None
    except MultiPartException:  # more than one part, or not a valid form
        raise InvalidUploadError('Send exactly one file in the form field "file"') from None
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise InvalidUploadError('Send exactly one file in the form field "file"')
        yield file
    finally:
        await form.close()
