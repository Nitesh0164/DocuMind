"""The shape of every error the API returns."""

from pydantic import BaseModel


class ErrorResponse(BaseModel):
    code: str  # stable and machine-readable, e.g. "not_found"
    message: str  # for people, may change
    request_id: str  # quote this to find the matching log lines
