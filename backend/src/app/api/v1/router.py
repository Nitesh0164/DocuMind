"""Collects every v1 route. main.py adds the /api/v1 prefix."""

from fastapi import APIRouter

from app.api.v1 import health

router = APIRouter()
router.include_router(health.router)
