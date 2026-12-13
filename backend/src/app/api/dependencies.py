"""Builds the services that routes ask for with `Depends`."""

from typing import Annotated

from fastapi import Depends, Request

from app.repositories.health import HealthRepository
from app.services.health import HealthService


def get_health_service(request: Request) -> HealthService:
    # engine and redis are created once, in the lifespan in app/main.py.
    state = request.app.state
    return HealthService(HealthRepository(state.engine, state.redis))


HealthServiceDep = Annotated[HealthService, Depends(get_health_service)]
