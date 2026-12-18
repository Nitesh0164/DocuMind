"""Application factory and ASGI entry point."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.uploads import FORM_OVERHEAD_BYTES
from app.api.v1.router import router as v1_router
from app.core.config import get_settings
from app.core.database import create_engine, create_session_factory
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from app.core.redis import create_redis
from app.llm.local_provider import LocalProvider, create_local_client
from app.llm.openai_embeddings import EMBEDDING_MODEL, OpenAIEmbeddings
from app.llm.openai_provider import OpenAIProvider, create_openai_client
from app.llm.tracing import LLMTracer, create_langfuse_client
from app.services.chat import ChatService
from app.services.cost_guard import CostGuard
from app.services.embeddings import EmbeddingService
from app.services.llm import LLMService
from app.services.retrieval import RetrievalService
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChromaStore, collection_name

API_V1_PREFIX = "/api/v1"
MAX_BODY_BYTES = 1024 * 1024  # for everything except uploads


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
    app.state.storage = LocalStorage(settings.upload_dir)
    openai_client = create_openai_client(settings)
    tracer = LLMTracer(
        create_langfuse_client(settings), capture_content=settings.langfuse_capture_content
    )
    # One budget for everything a user does: questions, answers and documents.
    guard = CostGuard(app.state.session_factory, settings.daily_cost_limit_usd)
    # Only if it is switched on. Otherwise nobody can choose it, and nothing connects to it.
    # LOCAL_MODEL_ENABLED offers it to everybody. LOCAL_MODEL_EXPERIMENTAL alone offers it to
    # admins only, because the model has not passed the quality gate.
    offers_local = settings.local_model_enabled or settings.local_model_experimental
    local_client = create_local_client(settings) if offers_local else None
    local_llm = None
    if local_client is not None:
        local_provider = LocalProvider(
            local_client,
            settings.local_model_name,
            timeout=settings.local_model_timeout_seconds,
            max_concurrent=settings.local_model_max_concurrent,
        )
        local_llm = LLMService(local_provider, tracer, guard)
    app.state.chat_service = ChatService(
        app.state.session_factory,
        RetrievalService(
            app.state.session_factory,
            EmbeddingService(OpenAIEmbeddings(openai_client), tracer, guard),
            ChromaStore(settings.chroma_url, collection_name(EMBEDDING_MODEL)),
        ),
        LLMService(OpenAIProvider(openai_client, settings.openai_model), tracer, guard),
        local=local_llm,
        local_is_experimental=not settings.local_model_enabled,
    )
    try:
        yield
    finally:
        await asyncio.to_thread(tracer.close)
        if local_client is not None:
            await local_client.close()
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
    app.add_middleware(
        BodySizeLimitMiddleware,
        default_limit=MAX_BODY_BYTES,
        limits_by_path={
            f"{API_V1_PREFIX}/documents": get_settings().max_upload_bytes + FORM_OVERHEAD_BYTES
        },
    )
    # Added last, so it wraps the one above: its errors need a request_id as well.
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(v1_router, prefix=API_V1_PREFIX)
    return app


# Not in create_app(): logging belongs to the whole process, not to one app object.
configure_logging(get_settings().log_level)

# Uvicorn imports this object: `uvicorn app.main:app`.
app = create_app()
