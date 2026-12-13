"""Health check of the running stack. Start it with `make up`."""

import pytest
from httpx import AsyncClient


@pytest.mark.integration
async def test_health_endpoint_reaches_the_real_database_and_redis() -> None:
    async with AsyncClient(base_url="http://127.0.0.1:8000") as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "checks": {"database": "ok", "redis": "ok"},
    }
