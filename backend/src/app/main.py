"""Application factory and ASGI entry point."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.core.database import create_engine, create_session_factory
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.redis import create_redis
from app.llm.openai_provider import OpenAIProvider, create_openai_client
from app.llm.tracing import LLMTracer, create_langfuse_client
from app.services.cost_guard import CostGuard
from app.services.llm import LLMService

API_V1_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Code before `yield` runs at startup, code after it at shutdown.

    No client connects yet, so the API starts even if a data store is down
    and /health can report it.
    """
    settings = get_settings()
    app.state.engine = create_engine(settings)
    app.state.session_factory = create_session_factory(app.state.engine)
    app.state.redis = create_redis(settings)
    openai_client = create_openai_client(settings)
    tracer = LLMTracer(
        create_langfuse_client(settings), capture_content=settings.langfuse_capture_content
    )
    app.state.llm_service = LLMService(
        OpenAIProvider(openai_client, settings.openai_model),
        tracer,
        CostGuard(app.state.session_factory, settings.daily_cost_limit_usd),
    )
    try:
        yield
    finally:
        await asyncio.to_thread(tracer.close)
        await openai_client.close()
        await app.state.redis.aclose()
        await app.state.engine.dispose()


def create_app() -> FastAPI:
    """Build a fresh, fully configured application.

    A factory lets every test create its own isolated app instead of sharing
    one global object.
    """
    app = FastAPI(
        title="DocuMind API",
        version="0.1.0",
        description="Multimodal RAG assistant that answers with exact sources.",
        openapi_url=f"{API_V1_PREFIX}/openapi.json",
        docs_url=f"{API_V1_PREFIX}/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(v1_router, prefix=API_V1_PREFIX)
    return app


# Not in create_app(): logging belongs to the whole process, not to one app object.
configure_logging(get_settings().log_level)

# Uvicorn imports this object: `uvicorn app.main:app`.
app = create_app()
