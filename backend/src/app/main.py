"""Application factory and ASGI entry point."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.rate_limits import limits_of
from app.api.uploads import FORM_OVERHEAD_BYTES
from app.api.v1.router import router as v1_router
from app.core.config import Settings, get_settings
from app.core.database import create_engine, create_session_factory
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.rate_limit import RateLimiter
from app.core.redis import create_redis
from app.llm.local_provider import LocalProvider, create_local_client
from app.llm.openai_embeddings import EMBEDDING_MODEL, OpenAIEmbeddings
from app.llm.openai_provider import OpenAIProvider, create_openai_client
from app.llm.tracing import LLMTracer, create_langfuse_client
from app.services.agent.document_tools import SearchDocuments, SummarizeDocument
from app.services.agent.report_tool import GenerateReport
from app.services.agent.service import AgentService
from app.services.agent.tools import Tool, Toolbox
from app.services.agent.web_tool import SearchWeb
from app.services.answer_cache import AnswerCache
from app.services.chat import ChatService
from app.services.cost_guard import CostGuard
from app.services.embeddings import EmbeddingService
from app.services.google_auth import GoogleSignIn
from app.services.google_identity import GoogleKeys, GoogleTokenVerifier, create_google_client
from app.services.google_nonce import GoogleNonceStore
from app.services.llm import LLMService
from app.services.media_texts import MediaTexts
from app.services.retrieval import RetrievalService
from app.services.web_search import WebSearchService
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChromaStore, collection_name
from app.websearch.tavily import TavilySearch, create_tavily_client

API_V1_PREFIX = "/api/v1"
DOCS_URL = f"{API_V1_PREFIX}/docs"
# What a page of an allowed origin may do. Our frontend sends nothing else.
CORS_METHODS = ["GET", "POST"]
CORS_REQUEST_HEADERS = ["Authorization", "Content-Type", "X-Request-ID"]
# What its code may read of an answer. Without this, a browser hides Retry-After from it.
CORS_EXPOSED_HEADERS = ["Retry-After", "X-Request-ID"]
MAX_BODY_BYTES = 1024 * 1024  # for everything except uploads


def create_agent(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    retrieval: RetrievalService,
    vectors: ChromaStore,
    llm: LLMService,
    tracer: LLMTracer,
    web_client: httpx.AsyncClient | None,
) -> AgentService | None:
    """The agent with its tools, or None if AGENT_ENABLED is off.

    `llm` is always the default model: the local one cannot use tools. The web search tool
    exists only if `web_client` is given. Even then, a run gets it only if the user allowed
    the web for that question.
    """
    if not settings.agent_enabled:
        return None
    tools: list[Tool[Any]] = [
        SearchDocuments(retrieval),
        SummarizeDocument(vectors, MediaTexts(session_factory), llm),
        GenerateReport(),
    ]
    if web_client is not None and settings.tavily_api_key is not None:
        searches = WebSearchService(
            session_factory,
            TavilySearch(web_client, settings.tavily_api_key),
            per_user_per_day=settings.web_searches_per_user_per_day,
            per_month=settings.web_searches_per_month,
        )
        tools.append(SearchWeb(searches))
    return AgentService(
        session_factory, llm, Toolbox(tools, tracer), max_cost=settings.agent_max_cost_usd
    )


def create_google_sign_in(
    settings: Settings, redis: Redis, client: httpx.AsyncClient | None
) -> GoogleSignIn | None:
    """What a login with Google needs, or None if GOOGLE_AUTH_ENABLED is off.

    `client` is given only if it is on. The settings have already checked that there is a
    real client ID, and that the keys can only be read from Google.
    """
    if client is None or settings.google_client_id is None:
        return None
    keys = GoogleKeys(
        client, str(settings.google_certs_url), timeout=settings.google_timeout_seconds
    )
    return GoogleSignIn(
        verifier=GoogleTokenVerifier(keys, settings.google_client_id),
        nonces=GoogleNonceStore(
            redis,
            ttl_seconds=settings.google_nonce_ttl_seconds,
            timeout=settings.google_nonce_timeout_seconds,
        ),
    )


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
    # The same client as the job queue uses. None: no route counts anything.
    app.state.rate_limiter = (
        RateLimiter(
            app.state.redis,
            limits_of(settings),
            secret=settings.jwt_secret,
            timeout=settings.rate_limit_timeout_seconds,
        )
        if settings.rate_limit_enabled
        else None
    )
    # Only if it is switched on. Otherwise nothing can connect to Google at all, and the
    # routes of that login answer 404. The same Redis client again.
    google_client = (
        create_google_client(settings.google_timeout_seconds)
        if settings.google_auth_enabled
        else None
    )
    app.state.google = create_google_sign_in(settings, app.state.redis, google_client)
    app.state.storage = LocalStorage(settings.upload_dir)
    openai_client = create_openai_client(settings)
    tracer = LLMTracer(
        create_langfuse_client(settings), capture_content=settings.langfuse_capture_content
    )
    # One budget for everything a user does: questions, answers and documents.
    guard = CostGuard(
        app.state.session_factory,
        settings.daily_cost_limit_usd,
        settings.daily_cost_limit_total_usd,
    )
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
    vectors = ChromaStore(settings.chroma_url, collection_name(EMBEDDING_MODEL))
    retrieval = RetrievalService(
        app.state.session_factory,
        EmbeddingService(OpenAIEmbeddings(openai_client), tracer, guard),
        vectors,
    )
    llm = LLMService(OpenAIProvider(openai_client, settings.openai_model), tracer, guard)
    # Only if it is switched on. Otherwise nothing can connect to Tavily at all.
    # The settings have already checked that it needs the agent and a real key.
    web_client = create_tavily_client(settings.tavily_url) if settings.web_search_enabled else None
    agent = create_agent(
        settings, app.state.session_factory, retrieval, vectors, llm, tracer, web_client
    )
    # The same Redis client again. None: every question is answered by the model.
    answer_cache = (
        AnswerCache(
            app.state.redis,
            ttl_seconds=settings.answer_cache_ttl_seconds,
            timeout=settings.answer_cache_timeout_seconds,
        )
        if settings.answer_cache_enabled
        else None
    )
    app.state.chat_service = ChatService(
        app.state.session_factory,
        retrieval,
        llm,
        local=local_llm,
        local_is_experimental=not settings.local_model_enabled,
        agent=agent,
        web_search=web_client is not None,
        cache=answer_cache,
    )
    try:
        yield
    finally:
        await asyncio.to_thread(tracer.close)
        if web_client is not None:
            await web_client.aclose()
        if google_client is not None:
            await google_client.aclose()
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
    settings = get_settings()
    docs = settings.api_docs_enabled
    app = FastAPI(
        title="DocuMind API",
        version="0.1.0",
        description="Multimodal RAG assistant that answers with exact sources.",
        openapi_url=f"{API_V1_PREFIX}/openapi.json" if docs else None,
        docs_url=DOCS_URL if docs else None,
        redoc_url=None,
        # A second page with a script in it, for a kind of login that we do not have.
        swagger_ui_oauth2_redirect_url=None,
        lifespan=lifespan,
    )
    # Each middleware wraps the ones that were added before it. So the last one sees a
    # request first, and an answer last.
    app.add_middleware(
        BodySizeLimitMiddleware,
        default_limit=MAX_BODY_BYTES,
        limits_by_path={
            f"{API_V1_PREFIX}/documents": settings.max_upload_bytes + FORM_OVERHEAD_BYTES
        },
    )
    # Wraps the one above: its errors need a request_id as well.
    app.add_middleware(RequestContextMiddleware)
    if settings.cors_origins:
        # Around the two above, so that their own answers (413, and 500 after a crash) get
        # the CORS headers too. Without them, the browser hides the answer from the page.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=CORS_METHODS,
            allow_headers=CORS_REQUEST_HEADERS,
            expose_headers=CORS_EXPOSED_HEADERS,
            # The login is a token in the Authorization header, never a cookie. So the
            # browser has nothing of its own to add, and must not be asked to.
            allow_credentials=False,
            max_age=600,  # seconds that a browser may remember the answer to a preflight
        )
    # The outermost one: no answer leaves without the security headers.
    app.add_middleware(
        SecurityHeadersMiddleware, hsts=settings.hsts_enabled, docs_path=DOCS_URL if docs else None
    )
    register_exception_handlers(app)
    app.include_router(v1_router, prefix=API_V1_PREFIX)
    return app


# Not in create_app(): logging belongs to the whole process, not to one app object.
configure_logging(get_settings().log_level)

# Uvicorn imports this object: `uvicorn app.main:app`.
app = create_app()
