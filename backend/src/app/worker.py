"""Background worker. docker-compose.yml has the command that starts it."""

import asyncio
from datetime import timedelta
from typing import Any, ClassVar
from uuid import UUID

from arq import Retry, cron, func
from arq.connections import RedisSettings
from arq.cron import CronJob
from arq.worker import Function
from structlog.contextvars import bind_contextvars

from app.core.config import get_settings
from app.core.database import create_engine, create_session_factory
from app.core.logging import build_log_config, configure_logging
from app.ingestion.limits import PdfLimits, VideoLimits
from app.llm.openai_embeddings import EMBEDDING_MODEL, OpenAIEmbeddings
from app.llm.openai_provider import OpenAIProvider, create_openai_client
from app.llm.openai_transcription import OpenAITranscription
from app.llm.tracing import LLMTracer, create_langfuse_client
from app.services.cost_guard import CostGuard
from app.services.document_cleanup import ATTEMPT_DURATION, DocumentCleanupService
from app.services.document_lock import DocumentLocks
from app.services.embeddings import EmbeddingService
from app.services.image_description import ImageDescriber
from app.services.ingestion import JOB_DURATION, IngestionService, RetryLaterError
from app.services.job_queue import CLEAN_JOB, INGEST_JOB, JobQueue
from app.services.llm import LLMService
from app.services.media_texts import MediaTexts
from app.services.transcription import TranscriptionService
from app.services.video_description import VideoDescriber
from app.services.visitor_chats import VisitorChats
from app.storage.local import LocalStorage
from app.vectorstore.chroma import COLLECTION_FAMILY, ChromaStore, collection_name

configure_logging(get_settings().log_level)

# arq replaces the logging setup after importing this file, so it must be told to use
# ours: `arq app.worker.WorkerSettings --custom-log-dict app.worker.LOG_CONFIG`.
LOG_CONFIG = build_log_config(get_settings().log_level)

Context = dict[Any, Any]


async def ping(ctx: Context) -> str:
    """Prove that jobs travel through Redis and get executed.

    arq passes `ctx` to every job. It holds shared resources and job details.
    """
    return "pong"


async def ingest_document(
    ctx: Context, owner_id: str, document_id: str, request_id: str | None = None
) -> None:
    """Process an uploaded file. `request_id` is the one of the upload, for the logs."""
    bind_contextvars(document_id=document_id, user_id=owner_id)
    if request_id:
        bind_contextvars(request_id=request_id)
    ingestion: IngestionService = ctx["ingestion"]
    try:
        await ingestion.ingest(UUID(owner_id), UUID(document_id))
    except RetryLaterError as error:
        raise Retry(defer=error.delay) from None


async def requeue_waiting(ctx: Context) -> None:
    """Find documents whose job was lost, or whose worker crashed."""
    ingestion: IngestionService = ctx["ingestion"]
    await ingestion.requeue_waiting(JobQueue(ctx["redis"]))


async def clean_deleted_document(
    ctx: Context, document_id: str, request_id: str | None = None
) -> None:
    """Remove the vectors and files of a deleted document. `request_id` is the one of the
    request that deleted it, for the logs."""
    bind_contextvars(document_id=document_id)
    if request_id:
        bind_contextvars(request_id=request_id)
    cleanup: DocumentCleanupService = ctx["cleanup"]
    await cleanup.clean(UUID(document_id))


async def queue_cleanups(ctx: Context) -> None:
    """Find deleted documents whose clean-up is due: new, lost, or to be tried again."""
    cleanup: DocumentCleanupService = ctx["cleanup"]
    await cleanup.queue_due(JobQueue(ctx["redis"]))


async def remove_ended_visits(ctx: Context) -> None:
    """Remove the chats of logins to a demo account that have ended. Nobody can open
    them any more: all tokens of such a login have expired."""
    chats: VisitorChats = ctx["visitor_chats"]
    settings = get_settings()
    await chats.remove_ended(
        timedelta(days=settings.refresh_token_days, minutes=settings.access_token_minutes)
    )


async def start(ctx: Context) -> None:
    """Runs once, before the first job. Nothing connects yet."""
    settings = get_settings()
    ctx["engine"] = create_engine(settings)
    sessions = create_session_factory(ctx["engine"])
    ctx["openai"] = create_openai_client(settings)
    ctx["tracer"] = LLMTracer(
        create_langfuse_client(settings), capture_content=settings.langfuse_capture_content
    )
    # The same two limits as in the API: an upload costs money in this process.
    guard = CostGuard(sessions, settings.daily_cost_limit_usd, settings.daily_cost_limit_total_usd)
    llm = LLMService(OpenAIProvider(ctx["openai"], settings.openai_model), ctx["tracer"], guard)
    texts = MediaTexts(sessions)
    speech = TranscriptionService(OpenAITranscription(ctx["openai"]), ctx["tracer"], guard)
    storage = LocalStorage(settings.upload_dir)
    # The family: a clean-up also looks into the collections of earlier embedding models.
    vectors = ChromaStore(
        settings.chroma_url, collection_name(EMBEDDING_MODEL), family=COLLECTION_FAMILY
    )
    # One for both: the clean-up must see the lock that the processing holds.
    locks = DocumentLocks(ctx["engine"])
    ctx["ingestion"] = IngestionService(
        sessions,
        storage,
        EmbeddingService(OpenAIEmbeddings(ctx["openai"]), ctx["tracer"], guard),
        vectors,
        PdfLimits(max_pages=settings.max_pdf_pages),
        ImageDescriber(texts, llm),
        VideoDescriber(
            texts, llm, speech, guard, VideoLimits(max_seconds=settings.max_video_seconds)
        ),
        locks=locks,
    )
    ctx["cleanup"] = DocumentCleanupService(sessions, storage, vectors, locks)
    ctx["visitor_chats"] = VisitorChats(sessions)


async def stop(ctx: Context) -> None:
    await asyncio.to_thread(ctx["tracer"].close)
    await ctx["openai"].close()
    await ctx["engine"].dispose()


async def bind_job_id(ctx: Context) -> None:
    """Put the job's ID on every log line of that job.

    arq runs each job in its own task, so IDs of parallel jobs cannot mix.
    """
    bind_contextvars(job_id=ctx["job_id"])


class WorkerSettings:
    """Read by the arq command line: which jobs exist and where Redis is."""

    functions: ClassVar[list[Function]] = [
        func(ping, keep_result=60),
        func(
            ingest_document,
            name=INGEST_JOB,
            # The job has a limit of its own, which can still tidy up. This one is only for
            # the case that the first one does not work.
            timeout=JOB_DURATION.total_seconds() + 30,
            # PostgreSQL counts the real attempts. Restarts of the worker count only here.
            max_tries=10,
        ),
        func(
            clean_deleted_document,
            name=CLEAN_JOB,
            # The attempt ends itself first. PostgreSQL counts the attempts and decides
            # when the next one starts, so arq does not try again by itself.
            timeout=ATTEMPT_DURATION.total_seconds() + 15,
            max_tries=1,
        ),
    ]
    cron_jobs: ClassVar[list[CronJob]] = [
        cron(requeue_waiting, second=0, run_at_startup=True, timeout=30),
        # Half a minute apart from the other one.
        cron(queue_cleanups, second=30, run_at_startup=True, timeout=30),
        # Once an hour is enough: an ended chat can be opened by nobody.
        cron(remove_ended_visits, minute=17, second=15, run_at_startup=True, timeout=60),
    ]
    on_startup = start
    on_shutdown = stop
    on_job_start = bind_job_id
    redis_settings = RedisSettings.from_dsn(str(get_settings().redis_url))
    # A job with the same ID cannot be queued while an old result exists. So keep none.
    keep_result = 0
    # Reading a file may need up to 1 GB of memory, so only two at a time.
    max_jobs = 2
    # Seconds between heartbeats in Redis. `arq --check` fails once they stop.
    health_check_interval = 15
