"""Application factory and ASGI entry point."""

from fastapi import FastAPI

API_V1_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    """Build a fresh, fully configured application.

    A factory lets every test create its own isolated app instead of sharing
    one global object.
    """
    return FastAPI(
        title="DocuMind API",
        version="0.1.0",
        description="Multimodal RAG assistant that answers with exact sources.",
        openapi_url=f"{API_V1_PREFIX}/openapi.json",
        docs_url=f"{API_V1_PREFIX}/docs",
        redoc_url=None,
    )


# Uvicorn imports this object: `uvicorn app.main:app`.
app = create_app()
