"""Asks the 20 questions, scores the answers and saves the result.

Run it from the folder `backend`. Without --yes it only shows the cost and pays nothing:

    uv run python ../evals/run_evals.py --name baseline
    uv run python ../evals/run_evals.py --name top-k-3 --top-k 3 --compare-to <baseline file>
    uv run python ../evals/run_evals.py --name local-tuned --answer-model local

With `--answer-model local` the model in llama-server writes the answers, through the same
code as in the app. The search and the judge stay with OpenAI, so such a run still costs a
little. Compare its result with others in evals/compare_models.py.

It uses the services of the app directly, but never its data: the evals have a database and
a ChromaDB collection of their own, and stored files go to a temporary folder. Both stay
between runs, with one user. So the PDFs are embedded only once, and the daily limit of the
app counts for all runs of a day together.

If OPENAI_BASE_URL leads to a fake OpenAI, the run is a trial. It uses yet another database,
and its result can never be compared with a real one.
"""

import argparse
import asyncio
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config as AlembicConfig
from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import URL, Connection, make_url, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from structlog.contextvars import bound_contextvars

from app.core.config import Settings, get_settings
from app.core.database import create_session_factory
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.ingestion.limits import CHUNK_TOKENS, OVERLAP_TOKENS, PdfLimits
from app.ingestion.pdf import PdfChunk, extract_chunks
from app.llm.base import DEFAULT_MAX_OUTPUT_TOKENS, ChatMessage, PaidModel, TokenUsage
from app.llm.local_provider import LocalProvider, create_local_client
from app.llm.openai_embeddings import EMBEDDING_MODEL, OpenAIEmbeddings
from app.llm.openai_provider import OpenAIProvider, create_openai_client
from app.llm.pricing import (
    EMBEDDING_PRICES,
    calculate_cost,
    charge_for,
    highest_usage,
)
from app.llm.prompts import ANSWER, JUDGE, get_prompt
from app.llm.tokenizer import load_tokenizer
from app.llm.tracing import LLMTracer
from app.models import Chunk, ContentType, Document, DocumentStatus, UsageLog, User
from app.repositories.usage import UsageRepository
from app.schemas.chat import ChatDone, ModelChoice
from app.services.chat import ChatService, build_messages
from app.services.cost_guard import CostGuard
from app.services.embeddings import EmbeddingService
from app.services.ingestion import IngestionService, RetryLaterError
from app.services.llm import LLMService, milliseconds_since
from app.services.retrieval import TOP_K, Passage, RetrievalService
from app.storage.local import LocalStorage
from app.vectorstore.chroma import ChromaStore, VectorStoreError, collection_name

ROOT = Path(__file__).resolve().parents[1]
PDF_FOLDER = ROOT / "sample_data"
QUESTIONS_FILE = ROOT / "evals" / "questions.json"
RESULTS = ROOT / "evals" / "results"
TRIAL_RESULTS = Path(tempfile.gettempdir()) / "documind-eval-trial"

DATABASE = "documind_eval"
TRIAL_DATABASE = "documind_eval_trial"
SERVER_NAME = "documind-docker"  # cluster_name in docker-compose.yml
USER_EMAIL = "evals@documind.invalid"  # nobody can log in with it

# Everything that can change a result. A real run needs it committed.
CODE = (
    "backend/src",
    "backend/uv.lock",
    "evals/run_evals.py",
    "evals/questions.json",
    "sample_data",
)

JUDGE_OPERATION = "eval_judge"
JUDGE_MAX_TOKENS = 300
GOOD_SCORE = 4
MAX_TOP_K = 10
EXPECTED_OUTPUT_TOKENS = 60  # an assumption, only for the estimate

Sessions = async_sessionmaker[AsyncSession]


class StopError(Exception):
    """The run cannot start or go on. The text is for the person at the keyboard."""


def say(line: str = "") -> None:
    sys.stdout.write(line + "\n")


# --- The questions and the result file ---


class Place(BaseModel):
    """One page of one file."""

    model_config = ConfigDict(frozen=True)

    file: str
    page: int


class Question(BaseModel):
    id: str
    type: Literal["single", "reworded", "multi", "unanswerable"]
    question: str
    answer: str | None
    sources: list[Place]


class Verdict(BaseModel):
    """What the judge must reply."""

    reason: str = Field(min_length=1)
    score: int = Field(ge=1, le=5, strict=True)


class QuestionResult(BaseModel):
    id: str
    type: str
    question: str
    expected_answer: str | None
    expected_pages: list[Place]
    answer: str
    refused: bool
    refusal_correct: bool
    retrieved_pages: list[Place]  # the best one first
    cited_pages: list[Place]
    # The text of each cited passage, in the order of cited_pages. For reading if a passage
    # really says what the answer claims. Empty in results from before 2026-12-18.
    cited_texts: list[str] = []
    # None for unanswerable questions: there is no right page and no right answer.
    retrieval_hit: bool | None
    citation_hit: bool | None
    score: int | None
    reason: str | None
    latency_ms: int
    app_cost_usd: Decimal
    judge_cost_usd: Decimal
    # True if a failed attempt may have been billed. Its highest cost is included then.
    cost_is_estimate: bool


class DocumentConfig(BaseModel):
    file: str
    sha256: str
    chunks: int
    index_id: UUID


class RunConfig(BaseModel):
    answer_model: str
    judge_model: str
    embedding_model: str
    answer_prompt: str
    judge_prompt: str
    top_k: int
    chunk_tokens: int
    overlap_tokens: int
    questions_sha256: str
    documents: list[DocumentConfig]
    git_commit: str
    git_dirty: bool


class Metrics(BaseModel):
    """Each rate is also given as numbers, because 20 questions are few."""

    correctness_average: float
    good_answers: int  # score 4 or 5
    citation_hits: int
    retrieval_hits: int
    answerable: int
    refusal_correct: int
    wrongly_answered: list[str]
    wrongly_refused: list[str]
    questions: int
    latency_p50_ms: int
    latency_p95_ms: int
    app_cost_usd: Decimal
    judge_cost_usd: Decimal


class Comparison(BaseModel):
    baseline: str
    worse: list[str]
    better: list[str]


class Run(BaseModel):
    name: str
    started_at: datetime
    trial: bool
    complete: bool
    failure: str | None
    config: RunConfig
    index_cost_usd: Decimal
    metrics: Metrics | None  # only for complete runs
    comparison: Comparison | None
    results: list[QuestionResult]


def load_questions() -> list[Question]:
    return TypeAdapter(list[Question]).validate_json(QUESTIONS_FILE.read_bytes())


# --- Scoring ---


def is_hit(expected: Sequence[Place], found: Sequence[Place]) -> bool | None:
    """Every expected page must be there. Additional ones do no harm."""
    return set(expected) <= set(found) if expected else None


def percentile(values: Sequence[int], percent: int) -> int:
    """The smallest value that at least this share of all values does not exceed."""
    return sorted(values)[math.ceil(len(values) * percent / 100) - 1]


def calculate_metrics(results: Sequence[QuestionResult]) -> Metrics:
    scores = [result.score for result in results if result.score is not None]
    latencies = [result.latency_ms for result in results]
    wrong = [result for result in results if not result.refusal_correct]
    return Metrics(
        correctness_average=round(sum(scores) / len(scores), 2),
        good_answers=sum(score >= GOOD_SCORE for score in scores),
        citation_hits=sum(result.citation_hit is True for result in results),
        retrieval_hits=sum(result.retrieval_hit is True for result in results),
        answerable=len(scores),
        refusal_correct=len(results) - len(wrong),
        wrongly_answered=[result.id for result in wrong if not result.refused],
        wrongly_refused=[result.id for result in wrong if result.refused],
        questions=len(results),
        latency_p50_ms=percentile(latencies, 50),
        latency_p95_ms=percentile(latencies, 95),
        app_cost_usd=sum((result.app_cost_usd for result in results), Decimal(0)),
        judge_cost_usd=sum((result.judge_cost_usd for result in results), Decimal(0)),
    )


def compare(
    name: str, baseline: Sequence[QuestionResult], run: Sequence[QuestionResult]
) -> Comparison:
    """List each question that got worse or better, and in what."""
    worse: list[str] = []
    better: list[str] = []
    for old, new in zip(baseline, run, strict=True):
        for what, before, after in (
            ("score", old.score or 0, new.score or 0),
            ("citation", old.citation_hit or 0, new.citation_hit or 0),
            ("refusal", old.refusal_correct, new.refusal_correct),
        ):
            if after != before:
                line = f"{new.id} {what}: {int(before)} -> {int(after)}"
                (worse if after < before else better).append(line)
    return Comparison(baseline=name, worse=worse, better=better)


def parse_verdict(reply: str) -> Verdict | None:
    """Models sometimes put JSON into a code block, so look for the braces."""
    found = re.search(r"\{.*\}", reply, re.DOTALL)
    try:
        return Verdict.model_validate_json(found[0]) if found else None
    except ValidationError:
        return None


# --- Which runs may be compared ---


def load_baseline(
    path: Path, config: RunConfig, questions: Sequence[Question], *, trial: bool
) -> Run:
    """Raise StopError if this run is no valid baseline for a run with `config`."""
    try:
        run = Run.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        raise StopError(f"{path} is not a result file.") from None
    ids = [question.id for question in questions]
    if not run.complete or run.failure or [result.id for result in run.results] != ids:
        raise StopError(f"{path.name} is incomplete, so it cannot be a baseline.")
    if run.trial != trial:
        raise StopError("A trial and a real run cannot be compared.")
    allowed = {"top_k", "git_commit", "git_dirty"}  # the code itself is compared by Git
    old, new = run.config.model_dump(exclude=allowed), config.model_dump(exclude=allowed)
    if different := [name for name in new if new[name] != old[name]]:
        raise StopError(f"Only top-k may differ from the baseline, but: {', '.join(different)}.")
    if not trial and git("diff", "--name-only", run.config.git_commit, "HEAD", "--", *CODE):
        raise StopError("The code has changed since the baseline. Run the baseline again.")
    return run


def git(*arguments: str) -> str:
    result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        ["git", *arguments],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def result_path(folder: Path, name: str, day: datetime) -> Path:
    path = folder / f"{day:%Y-%m-%d}-{name}.json"
    if path.exists():
        raise StopError(f"{path} exists already. Choose another name.")
    return path


# --- Our own database ---


def evals_url(app_url: str, *, trial: bool) -> URL:
    """The address of the app, but with the database of the evals."""
    url = make_url(app_url)
    if url.host not in ("127.0.0.1", "localhost"):
        raise StopError("The evals run only with the PostgreSQL on this computer.")
    return url.set(database=TRIAL_DATABASE if trial else DATABASE)


def evals_collection(*, trial: bool) -> str:
    return f"{'evals-trial' if trial else 'evals'}-{EMBEDDING_MODEL}"


def migrate(connection: Connection) -> None:
    config = AlembicConfig(ROOT / "backend" / "alembic.ini")
    config.attributes["connection"] = connection  # see migrations/env.py
    command.upgrade(config, "head")


async def prepare_database(url: URL) -> None:
    """Create it if it is missing, and bring its tables up to date. Never deletes anything."""
    if url.database not in (DATABASE, TRIAL_DATABASE):
        raise StopError(f"{url.database} is not a database of the evals.")
    admin = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as connection:
            if await connection.scalar(text("SHOW cluster_name")) != SERVER_NAME:
                raise StopError("This is not DocuMind's PostgreSQL. Run `make up` first.")
            known = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
            )
            if not known:
                await connection.execute(text(f"CREATE DATABASE {url.database}"))
    finally:
        await admin.dispose()
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(migrate)
    finally:
        await engine.dispose()


async def get_user(sessions: Sessions) -> UUID:
    """Always the same user, because the daily limit counts per user."""
    async with sessions() as session:
        user = await session.scalar(select(User).where(User.email == USER_EMAIL))
        if user is None:
            user = User(email=USER_EMAIL, password_hash="!")  # noqa: S106 - no valid hash
            session.add(user)
            await session.commit()
        return user.id


# --- The index ---


@dataclass(frozen=True)
class Pdf:
    path: Path
    sha256: str
    chunks: list[PdfChunk]


async def read_pdfs(limits: PdfLimits) -> list[Pdf]:
    """Read and split the files like the app does. This is free."""
    return [
        Pdf(path, hashlib.sha256(path.read_bytes()).hexdigest(), await extract_chunks(path, limits))
        for path in sorted(PDF_FOLDER.glob("*.pdf"))
    ]


class EvalIndex:
    """Keeps exactly the PDFs of sample_data indexed, and buys only what is missing."""

    def __init__(self, sessions: Sessions, vectors: ChromaStore, user_id: UUID) -> None:
        self._sessions = sessions
        self._vectors = vectors
        self._user_id = user_id

    async def find(self, pdfs: Sequence[Pdf]) -> list[DocumentConfig] | None:
        """Return None if a PDF is missing or was split in another way."""
        async with self._sessions() as session:
            documents = (
                await session.scalars(select(Document).where(Document.owner_id == self._user_id))
            ).all()
            if len(documents) != len(pdfs):
                return None
            by_hash = {document.file_hash: document for document in documents}
            found = []
            for pdf in pdfs:
                document = by_hash.get(pdf.sha256)
                if not document or document.status != DocumentStatus.READY or not document.claim_id:
                    return None
                rows = await session.execute(
                    select(Chunk.page, Chunk.token_count)
                    .where(Chunk.document_id == document.id)
                    .order_by(Chunk.position)
                )
                if [tuple(row) for row in rows] != [(c.page, len(c.tokens)) for c in pdf.chunks]:
                    return None
                found.append(
                    DocumentConfig(
                        file=pdf.path.name,
                        sha256=pdf.sha256,
                        chunks=len(pdf.chunks),
                        index_id=document.claim_id,
                    )
                )
        return found

    async def rebuild(
        self, pdfs: Sequence[Pdf], embeddings: EmbeddingService, limits: PdfLimits
    ) -> None:
        await self._delete_all()
        with tempfile.TemporaryDirectory(prefix="documind-evals-") as folder:
            storage = LocalStorage(Path(folder, "files"))
            service = IngestionService(self._sessions, storage, embeddings, self._vectors, limits)
            for pdf in pdfs:
                document = Document(
                    id=uuid4(),
                    owner_id=self._user_id,
                    filename=pdf.path.name,
                    type=ContentType.PDF,
                    size_bytes=pdf.path.stat().st_size,
                    file_hash=pdf.sha256,
                    storage_key=f"{self._user_id}/{pdf.sha256}",
                )
                copy = Path(folder, pdf.path.name)
                shutil.copyfile(pdf.path, copy)
                await storage.save(document.storage_key, copy)
                async with self._sessions() as session:
                    session.add(document)
                    await session.commit()
                try:
                    await service.ingest(self._user_id, document.id)
                except RetryLaterError:
                    raise StopError(f"{pdf.path.name} could not be indexed. Try again.") from None

    async def _delete_all(self) -> None:
        async with self._sessions() as session:
            documents = await session.scalars(
                select(Document).where(Document.owner_id == self._user_id)
            )
            for document in documents.all():
                existing = await self._vectors.find_existing(
                    self._user_id, document.id, EMBEDDING_MODEL
                )
                await self._vectors.delete_indexes(self._user_id, document.id, existing.index_ids)
                await session.delete(document)
            await session.commit()


# --- Asking and judging ---


class RecordingRetrieval(RetrievalService):
    """Remembers what it found, to see if the search or the model made a mistake."""

    found: Sequence[Passage] = ()

    async def search(
        self, owner_id: UUID, question: str, *, indexes: Sequence[UUID] | None = None
    ) -> list[Passage]:
        self.found = ()
        passages = await super().search(owner_id, question, indexes=indexes)
        self.found = passages
        return passages


class Judge:
    def __init__(self, llm: LLMService, user_id: UUID) -> None:
        self._llm = llm
        self._user_id = user_id

    async def grade(self, question: Question, answer: str) -> Verdict:
        """The judge is not told about the settings of the run, or that there are citations."""
        messages = judge_messages(question, answer)
        for _ in range(2):
            result = await self._llm.complete(
                messages,
                operation=JUDGE_OPERATION,
                user_id=self._user_id,
                prompt=get_prompt(JUDGE),
                max_output_tokens=JUDGE_MAX_TOKENS,
            )
            if verdict := parse_verdict(result.text):
                return verdict
        raise StopError("the judge gave no valid verdict")


def judge_messages(question: Question, answer: str) -> list[ChatMessage]:
    content = {
        "question": question.question,
        "expected_answer": question.answer,
        "answer": re.sub(r"\s*\[\d+\]", "", answer),
    }
    return [
        ChatMessage("system", get_prompt(JUDGE).template),
        ChatMessage("user", json.dumps(content, ensure_ascii=False)),
    ]


class Evaluator:
    def __init__(
        self,
        sessions: Sessions,
        retrieval: RecordingRetrieval,
        chat: ChatService,
        judge: Judge,
        user_id: UUID,
        run_id: str,
        model: ModelChoice = "default",
    ) -> None:
        self._sessions = sessions
        self._retrieval = retrieval
        self._chat = chat
        self._judge = judge
        self._user_id = user_id
        self._run_id = run_id
        self._model: ModelChoice = model  # who writes the answers. The judge is never local

    async def evaluate(self, question: Question) -> QuestionResult:
        """Raises AppError or StopError. Then the whole run is incomplete."""
        request_id = f"eval-{self._run_id}-{question.id}"
        with bound_contextvars(request_id=request_id):  # marks the usage row of the judge
            answer, done, latency_ms = await self._ask(question.question)
            verdict = await self._grade(question, answer, refused=done.refused)
        if done.cost_usd is None:
            raise StopError("the cost of an answer cannot be read")
        judge = await read_costs(self._sessions, request_id)
        cited = [Place(file=s.filename, page=s.page or 0) for s in done.sources]
        retrieved = [Place(file=p.filename, page=p.page or 0) for p in self._retrieval.found]
        texts = {passage.chunk_id: passage.text for passage in self._retrieval.found}
        return QuestionResult(
            id=question.id,
            type=question.type,
            question=question.question,
            expected_answer=question.answer,
            expected_pages=question.sources,
            answer=answer,
            refused=done.refused,
            refusal_correct=done.refused == (question.answer is None),
            retrieved_pages=retrieved,
            cited_pages=cited,
            cited_texts=[texts[source.chunk_id] for source in done.sources],
            retrieval_hit=is_hit(question.sources, retrieved),
            citation_hit=is_hit(question.sources, cited),
            score=verdict.score if verdict else None,
            reason=verdict.reason if verdict else None,
            latency_ms=latency_ms,
            app_cost_usd=done.cost_usd,
            judge_cost_usd=judge.total,
            cost_is_estimate=done.cost_is_estimate or judge.is_estimate,
        )

    async def _ask(self, question: str) -> tuple[str, ChatDone, int]:
        """Each question gets a new conversation."""
        pieces: list[str] = []
        done: ChatDone | None = None
        started_at = time.perf_counter()
        answers = self._chat.answer(self._user_id, question, None, self._model)
        async with aclosing(answers) as events:
            async for event in events:
                if isinstance(event, ChatDone):
                    done = event
                else:
                    pieces.append(event.text)
        latency_ms = milliseconds_since(started_at)
        if done is None:
            raise StopError("the answer has no end")
        return "".join(pieces).strip(), done, latency_ms

    async def _grade(self, question: Question, answer: str, *, refused: bool) -> Verdict | None:
        if question.answer is None:
            return None  # counted by the refusal accuracy
        if refused:
            return Verdict(reason="Refused, although the documents have the answer.", score=1)
        return await self._judge.grade(question, answer)


@dataclass(frozen=True)
class Costs:
    total: Decimal
    is_estimate: bool


async def read_costs(sessions: Sessions, request_id: str) -> Costs:
    """Not for answers of the chat: those have an ID of their own, and tell their cost."""
    async with sessions() as session:
        rows = (
            await session.scalars(select(UsageLog).where(UsageLog.request_id == request_id))
        ).all()
    return Costs(
        total=sum((row.cost_usd for row in rows), Decimal(0)),
        is_estimate=any(row.is_estimate for row in rows),
    )


async def check_local_model(client: AsyncOpenAI, name: str) -> None:
    """Raise StopError unless llama-server runs, and with the model that the result will name.

    llama-server reports the name it was started with (--alias). Without this check, a run
    could be saved under the name of another model.
    """
    try:
        async with asyncio.timeout(10):
            served = [model.id async for model in client.models.list()]
    except (OpenAIError, TimeoutError):
        raise StopError(
            "llama-server does not answer. Start it with: "
            "docker compose --profile local up -d llama"
        ) from None
    if served != [name]:
        raise StopError(
            f"llama-server runs {', '.join(served) or 'no model'}, but LOCAL_MODEL_NAME is {name}."
        )


# --- The cost before a run ---


@dataclass(frozen=True)
class Estimate:
    index: Decimal
    answers: Decimal
    judge: Decimal
    # The cost guard reserves this much for a single call. It must still fit at the end.
    largest_reservation: Decimal

    @property
    def total(self) -> Decimal:
        return self.index + self.answers + self.judge


def estimate_cost(
    answerer: PaidModel,
    judge: PaidModel,
    pdfs: Sequence[Pdf],
    questions: Sequence[Question],
    top_k: int,
    *,
    index_exists: bool,
) -> Estimate:
    """What OpenAI will probably charge. Passages have the average size of a chunk.

    `answerer` writes the answers and `judge` scores them. The local model has a price of
    zero, so its answers cost only the embedding of each question.
    """
    count = load_tokenizer()
    chunks = [chunk for pdf in pdfs for chunk in pdf.chunks]
    chunk_tokens = sum(len(chunk.tokens) for chunk in chunks)

    def cost_of(model: PaidModel, messages: Sequence[ChatMessage], more_tokens: int = 0) -> Decimal:
        tokens = sum(len(count(message.content)) for message in messages) + more_tokens
        return calculate_cost(model.price, TokenUsage(tokens, EXPECTED_OUTPUT_TOKENS))

    def reservation(model: PaidModel, messages: Sequence[ChatMessage], limit: int) -> Decimal:
        highest = charge_for(model.price, highest_usage(messages, limit))
        return highest.times(model.max_attempts).cost

    def fake_passages(texts: Sequence[str]) -> list[Passage]:
        return [Passage(uuid4(), uuid4(), "", None, text) for text in texts]

    passages = fake_passages([""] * top_k)
    largest = sorted((chunk.text for chunk in chunks), key=lambda text: -len(text.encode()))
    longest_question = max((question.question for question in questions), key=len)
    longest_answer = build_messages(longest_question, fake_passages(largest[:top_k]))
    longest_verdict = max(
        (judge_messages(q, q.answer or "") for q in questions),
        key=lambda messages: len(messages[1].content.encode()),
    )
    embedding = EMBEDDING_PRICES[EMBEDDING_MODEL]
    return Estimate(
        index=Decimal(0)
        if index_exists
        else calculate_cost(embedding, TokenUsage(chunk_tokens, 0)),
        answers=sum(
            (
                cost_of(
                    answerer,
                    build_messages(question.question, passages),
                    top_k * chunk_tokens // len(chunks),
                )
                + calculate_cost(embedding, TokenUsage(len(count(question.question)), 0))
                for question in questions
            ),
            Decimal(0),
        ),
        judge=sum(
            (
                # The answer will be about as long as the expected one.
                cost_of(judge, judge_messages(question, question.answer))
                for question in questions
                if question.answer is not None
            ),
            Decimal(0),
        ),
        largest_reservation=max(
            reservation(answerer, longest_answer, DEFAULT_MAX_OUTPUT_TOKENS),
            reservation(judge, longest_verdict, JUDGE_MAX_TOKENS),
        ),
    )


# --- The run ---


def dollars(amount: Decimal) -> str:
    return f"${amount:.5f}"


def show_estimate(estimate: Estimate, spent: Decimal, limit: Decimal) -> None:
    say(f"Estimated cost: {dollars(estimate.total)}")
    say(f"  index {dollars(estimate.index)}")
    say(f"  answers {dollars(estimate.answers)}")
    say(f"  judge {dollars(estimate.judge)}")
    say(f"Spent by evals today: {dollars(spent)} of at most {dollars(limit)}")


def show_run(run: Run) -> None:
    say()
    say("id   type          search  cited  refusal  score  seconds  cost")
    for r in run.results:
        marks = {True: "yes", False: "NO", None: "-"}
        found, cited = marks[r.retrieval_hit], marks[r.citation_hit]
        say(
            f"{r.id}  {r.type:<12}  {found:<6}  {cited:<5}  "
            f"{'ok' if r.refusal_correct else 'WRONG':<7}  {r.score or '-':<5}  "
            f"{r.latency_ms / 1000:>7.2f}  {dollars(r.app_cost_usd)}"
        )
    say()
    if run.metrics is None:
        say(f"INCOMPLETE: {run.failure}. This run has no metrics and cannot be a baseline.")
        return
    m = run.metrics
    good = f"{m.good_answers}/{m.answerable}"
    say(f"Correctness        {m.correctness_average} of 5, good answers {good}")
    say(f"Citation hits      {m.citation_hits}/{m.answerable}")
    say(f"Retrieval hits     {m.retrieval_hits}/{m.answerable}")
    say(
        f"Refusal accuracy   {m.refusal_correct}/{m.questions}"
        f"  (wrongly answered: {', '.join(m.wrongly_answered) or 'none'};"
        f" wrongly refused: {', '.join(m.wrongly_refused) or 'none'})"
    )
    say(f"Latency            p50 {m.latency_p50_ms} ms, p95 {m.latency_p95_ms} ms")
    say(f"Cost               app {dollars(m.app_cost_usd)}, judge {dollars(m.judge_cost_usd)}")
    if run.comparison:
        say()
        say(f"Compared with {run.comparison.baseline}")
        say(f"  worse:  {'; '.join(run.comparison.worse) or 'nothing'}")
        say(f"  better: {'; '.join(run.comparison.better) or 'nothing'}")


async def ask_all(
    evaluator: Evaluator, questions: Sequence[Question]
) -> tuple[list[QuestionResult], str | None]:
    """Stop at the first failure: an incomplete run is useless, so do not pay for the rest."""
    results: list[QuestionResult] = []
    for question in questions:
        try:
            results.append(await evaluator.evaluate(question))
        except AppError as error:
            return results, f"{question.id}: {error.code}"
        except StopError as error:
            return results, f"{question.id}: {error}"
        say(f"{question.id} done")
    return results, None


async def run_evals(arguments: argparse.Namespace, settings: Settings) -> bool:
    """Returns False if the run is incomplete."""
    started_at = datetime.now(UTC)
    run_id = uuid4().hex[:8]
    client = create_openai_client(settings)
    trial = client.base_url.host != "api.openai.com"
    # Made here and not from LOCAL_MODEL_ENABLED: that switch is for users of the app.
    local_client = create_local_client(settings) if arguments.answer_model == "local" else None
    folder = TRIAL_RESULTS if trial else RESULTS
    path = result_path(folder, arguments.name, started_at)
    dirty = bool(git("status", "--porcelain", "--", *CODE))

    url = evals_url(str(settings.database_url), trial=trial)
    collection = evals_collection(trial=trial)
    if collection == collection_name(EMBEDDING_MODEL):
        raise StopError("This is the collection of the app.")
    await prepare_database(url)
    engine = create_async_engine(url, pool_pre_ping=True, hide_parameters=True)
    try:
        sessions = create_session_factory(engine)
        user_id = await get_user(sessions)
        limits = PdfLimits(max_pages=settings.max_pdf_pages)
        pdfs, questions = await read_pdfs(limits), load_questions()

        tracer = LLMTracer(None, capture_content=False)  # nothing goes to Langfuse
        guard = CostGuard(sessions, settings.daily_cost_limit_usd)
        provider = OpenAIProvider(client, settings.openai_model)
        llm = LLMService(provider, tracer, guard)
        answerer: PaidModel = provider
        local_llm = None
        if local_client is not None:
            local = LocalProvider(
                local_client,
                settings.local_model_name,
                timeout=settings.local_model_timeout_seconds,
                max_concurrent=1,  # one by one, so that the seconds can be compared
            )
            await check_local_model(local_client, local.model)
            local_llm = LLMService(local, tracer, guard)
            answerer = local
        embeddings = EmbeddingService(OpenAIEmbeddings(client), tracer, guard)
        vectors = ChromaStore(settings.chroma_url, collection)
        index = EvalIndex(sessions, vectors, user_id)
        documents = await index.find(pdfs)

        if arguments.compare_to and documents is None:
            raise StopError("The index of the baseline is gone. Run the baseline again.")

        def describe(documents: list[DocumentConfig]) -> RunConfig:
            return RunConfig(
                answer_model=answerer.model,
                judge_model=provider.model,
                embedding_model=EMBEDDING_MODEL,
                answer_prompt=get_prompt(ANSWER).label,
                judge_prompt=get_prompt(JUDGE).label,
                top_k=arguments.top_k,
                chunk_tokens=CHUNK_TOKENS,
                overlap_tokens=OVERLAP_TOKENS,
                questions_sha256=hashlib.sha256(QUESTIONS_FILE.read_bytes()).hexdigest(),
                documents=documents,
                git_commit=git("rev-parse", "HEAD"),
                git_dirty=dirty,
            )

        baseline = None
        if arguments.compare_to and documents is not None:
            baseline = load_baseline(
                arguments.compare_to, describe(documents), questions, trial=trial
            )

        estimate = estimate_cost(
            answerer, provider, pdfs, questions, arguments.top_k, index_exists=documents is not None
        )
        async with sessions() as session:
            spent = await UsageRepository(session).cost_today(user_id)
        limit = settings.daily_cost_limit_usd
        say(f"{'TRIAL with a fake OpenAI' if trial else 'REAL run'}: {arguments.name}")
        say(f"Database {url.database}, collection {collection}, top-k {arguments.top_k}")
        say(f"Answers by {answerer.name}/{answerer.model}, judged by {provider.model}")
        show_estimate(estimate, spent, limit)
        if spent + estimate.total + estimate.largest_reservation > limit:
            raise StopError("This does not fit into today's limit. It starts again at 00:00 UTC.")
        if not arguments.yes:
            say("Nothing was paid. Add --yes to start.")
            return True
        if dirty and not trial:
            raise StopError("Commit the code first, so that the result belongs to one commit.")

        index_request = f"eval-{run_id}-index"
        if documents is None:
            say("Indexing the PDFs")
            with bound_contextvars(request_id=index_request):
                await index.rebuild(pdfs, embeddings, limits)
            documents = await index.find(pdfs)
            if documents is None:
                raise StopError("The PDFs could not be indexed. The log says why.")

        retrieval = RecordingRetrieval(sessions, embeddings, vectors, arguments.top_k)
        evaluator = Evaluator(
            sessions,
            retrieval,
            ChatService(sessions, retrieval, llm, local_llm),
            Judge(llm, user_id),
            user_id,
            run_id,
            arguments.answer_model,
        )
        results, failure = await ask_all(evaluator, questions)
        run = Run(
            name=arguments.name,
            started_at=started_at,
            trial=trial,
            complete=failure is None,
            failure=failure,
            config=describe(documents),
            index_cost_usd=(await read_costs(sessions, index_request)).total,
            metrics=calculate_metrics(results) if failure is None else None,
            comparison=compare(arguments.compare_to.name, baseline.results, results)
            if baseline and failure is None
            else None,
            results=results,
        )
    finally:
        if local_client is not None:
            await local_client.close()
        await client.close()
        await engine.dispose()

    if not run.complete:  # this name never blocks the next attempt
        path = folder / f"{path.stem}-incomplete-{run_id}.json"
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(run.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")
    show_run(run)
    say()
    say(f"Saved as {path}")
    return run.complete


def parse_arguments(arguments: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Measure the quality of the answers.")
    parser.add_argument("--name", required=True, help="for the result file, such as baseline")
    parser.add_argument("--top-k", type=int, default=TOP_K, help="passages for each question")
    parser.add_argument("--compare-to", type=Path, help="the result file of the baseline")
    parser.add_argument(
        "--answer-model",
        choices=["default", "local"],
        default="default",
        help="who writes the answers: OPENAI_MODEL, or the model in llama-server",
    )
    parser.add_argument("--yes", action="store_true", help="start, and pay for it")
    parsed = parser.parse_args(arguments)
    if not re.fullmatch(r"[a-z0-9-]{1,50}", parsed.name):
        parser.error("--name may have only small letters, digits and hyphens")
    if not 1 <= parsed.top_k <= MAX_TOP_K:
        parser.error(f"--top-k must be between 1 and {MAX_TOP_K}")
    if parsed.top_k != TOP_K and parsed.compare_to is None:
        parser.error("an experiment needs --compare-to")
    return parsed


def main() -> None:
    arguments = parse_arguments()
    configure_logging("WARNING")
    try:
        complete = asyncio.run(run_evals(arguments, get_settings()))
    except StopError as error:
        sys.exit(f"Stopped: {error}")
    except (OSError, VectorStoreError):
        sys.exit("Stopped: PostgreSQL or ChromaDB does not answer. Run `make up` first.")
    sys.exit(0 if complete else 1)


if __name__ == "__main__":
    main()
