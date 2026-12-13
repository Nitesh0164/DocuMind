"""The shape of the health report."""

from typing import Literal

from pydantic import BaseModel

CheckStatus = Literal["ok", "unavailable"]


class HealthChecks(BaseModel):
    database: CheckStatus
    redis: CheckStatus


class HealthResponse(BaseModel):
    status: CheckStatus  # "ok" only if every check is "ok"
    checks: HealthChecks
