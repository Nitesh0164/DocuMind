"""Collects every v1 route. main.py adds the /api/v1 prefix."""

from fastapi import APIRouter

from app.api.v1 import admin, auth, chat, documents, health

router = APIRouter()
router.include_router(health.router)
router.include_router(auth.router)
router.include_router(documents.router)
router.include_router(chat.router)
router.include_router(admin.router)
