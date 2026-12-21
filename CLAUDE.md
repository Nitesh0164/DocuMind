\# DocuMind — permanent rules for Claude



\## Who I am

Nitesh, software engineer learning AI engineering. I must be able to explain

every line in interviews, so teach while you build.



\## Project

DocuMind: enterprise-grade multimodal RAG assistant. The full brief and phase

plan are in PLAN.md. Always read PLAN.md and NOTES.md before starting work,

and continue from the first unfinished phase.



\## Stack (do not add frameworks without asking)

Backend: Python 3.11, FastAPI, Pydantic v2, pydantic-settings,

SQLAlchemy 2.0 (async) + Alembic, PostgreSQL 16, Redis 7, arq (background jobs),

ChromaDB, LlamaIndex, OpenAI SDK, PyMuPDF, ffmpeg, Langfuse, structlog.

Rate limits: our own async limiter on Redis (app/core/rate_limit.py). Not slowapi: it

calls Redis without await and blocks the event loop (see NOTES.md, Phase 9.1a).

Frontend: React 18 + Vite + TypeScript + Tailwind CSS + shadcn/ui + TanStack Query.

Quality: pytest + pytest-asyncio + pytest-cov, ruff, mypy (strict), pre-commit,

ESLint, Vitest.

Infra: uv for Python deps (pyproject.toml), Docker, Docker Compose,

GitHub Actions, Caddy (HTTPS in front of nginx), one cloud VM with the production

compose stack (Azure for Students). Not Render: see docs/deployment.md.



\## Architecture rules

\- Layered: api (routes) -> services (business logic) -> repositories (DB) -> models.

&#x20; Routes never touch the DB or OpenAI directly.

\- All API routes under /api/v1. Every request/response is a Pydantic schema.

\- Settings only via app/core/config.py. Never hardcode keys, URLs or paths.

\- All prompts in app/llm/prompts.py with a version string.

\- Every LLM call goes through app/llm/ provider interface (OpenAI + local model

&#x20; implement the same protocol), with retries, timeout, token + cost tracking,

&#x20; Langfuse tracing.

\- Structured JSON logging with a request\_id on every log line. Never print().

\- Central exception handlers; errors return {code, message, request\_id}.

\- Multi-tenant safety: every document query is filtered by owner\_id.

\- Storage behind an interface (local disk now, S3-ready later).

\- Rate limits: every route names one rule from app/api/rate_limits.py in its decorator.

&#x20; Counters are atomic Lua fixed windows in Redis, awaited with a timeout. A route that

&#x20; changes something must fail closed (503) when Redis does not answer.



\## Cost rules (I have a $5 OpenAI budget)

\- Use gpt-6-luna (the default, set by OPENAI\_MODEL) and text-embedding-3-small only, plus
&#x20; gpt-transcribe for the speech in videos (approved for Phase 6.2).
&#x20; Never switch to bigger models. gpt-4o-mini still works, but OpenAI shuts it down on
&#x20; 2027-01-14.

\- Tests NEVER call real OpenAI: mock it. CI has no API key.

\- Cache embeddings; never re-index unchanged files.



\## Workflow for every phase and step

1\. PLAN: show files to create/change, key functions, and the design choice with

&#x20;  one alternative you rejected and why. Then STOP and wait for my "ok".

2\. BUILD in small steps. After each step, run: ruff check, ruff format --check,

&#x20;  mypy, pytest (backend) / npm run lint, npm test, npm run build (frontend).

&#x20;  Fix every failure before moving on.

3\. VERIFY: give me exact commands to try it manually and what I should see.

4\. NOTES: append to NOTES.md using the template below. This is mandatory

&#x20;  after EVERY completed step, without me asking.

5\. GIT: suggest the branch name, a Conventional Commit message, and the exact

&#x20;  git + gh commands. Never run git commit, push or merge yourself.

6\. Then STOP and tell me the next step and its estimated time.



\## NOTES.md template (append, never rewrite old entries)

\## <date> — Phase X.Y: <step name>

\*\*Built:\*\* 2–3 lines in plain English.

\*\*Files:\*\* list of files created/changed.

\*\*How it works:\*\* short explanation a beginner can follow.

\*\*Key concepts:\*\* each AI/backend concept used, explained in 2–3 lines.

\*\*Decisions:\*\* choice made + alternative rejected + why.

\*\*Commands:\*\* how to run/test this part.

\*\*Interview Q\&A:\*\* 3 likely interview questions with short model answers.

\*\*Gotchas:\*\* errors we hit and how we fixed them.



\## Never

\- Never read, print or commit .env.

\- Never skip tests or disable type checks to make something pass.

\- Never invent numbers in README; only use real values from evals/results/.

