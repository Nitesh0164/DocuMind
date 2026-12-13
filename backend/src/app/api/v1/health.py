"""GET /api/v1/health"""

from http import HTTPStatus

from fastapi import APIRouter, Response

from app.api.dependencies import HealthServiceDep
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    responses={HTTPStatus.SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
async def get_health(response: Response, service: HealthServiceDep) -> HealthResponse:
    """Report whether PostgreSQL and Redis answer.

    The 503 answer keeps the report instead of using ErrorResponse, because the
    point is to show which part failed. It is the only exception to that rule.
    """
    report = await service.check()
    if report.status != "ok":
        response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
    return report
