# DocuMind — Engineering Notes

Learning log for DocuMind. One entry is appended to the [Log](#log) after every
completed step. Old entries are never rewritten. The full brief is in `PLAN.md`,
the working rules are in `CLAUDE.md`.

## Table of contents

- [Progress](#progress)
  - [Phase 0 — Scaffold](#phase-0--scaffold)
  - [Phase 1 — Database + auth](#phase-1--database--auth)
  - [Phase 2 — LLM layer](#phase-2--llm-layer)
  - [Phase 3 — Ingestion + RAG](#phase-3--ingestion--rag)
  - [Phase 4 — Evals](#phase-4--evals)
  - [Phase 5 — Frontend](#phase-5--frontend)
  - [Phase 6 — Multimodal](#phase-6--multimodal)
  - [Phase 7 — Fine-tuning](#phase-7--fine-tuning)
  - [Phase 8 — Agent](#phase-8--agent)
  - [Phase 9 — Production hardening](#phase-9--production-hardening)
  - [Phase 10 — Ship](#phase-10--ship)
  - [Phase 11 — Docs + demo](#phase-11--docs--demo)
- [Log](#log)

## Progress

### Phase 0 — Scaffold

- [x] 0.1 Monorepo structure + Makefile
- [x] 0.2 docker-compose: postgres, redis, api, worker, frontend
- [ ] 0.3 Core: config, JSON logging, exception handlers, health check
- [ ] 0.4 Tooling: pre-commit, .env.example, pytest coverage, test DB fixture

### Phase 1 — Database + auth

- [ ] 1.1 SQLAlchemy async models + Alembic migrations
- [ ] 1.2 Register, login, JWT, argon2, roles

### Phase 2 — LLM layer

- [ ] 2.1 LLMProvider protocol + OpenAIProvider (retries, cost, tracing)
- [ ] 2.2 Versioned prompt registry + daily cost guard

### Phase 3 — Ingestion + RAG

- [ ] 3.1 Upload API + storage interface
- [ ] 3.2 arq ingestion job: PDF to chunks to embeddings to ChromaDB
- [ ] 3.3 Retrieval + cited, streaming chat

### Phase 4 — Evals

- [ ] 4.1 20 Q&A evaluation set
- [ ] 4.2 Eval runner, baseline and one experiment

### Phase 5 — Frontend

- [ ] 5.1 Auth pages, protected routes, API client
- [ ] 5.2 App layout, uploads, streaming chat, source cards

### Phase 6 — Multimodal

- [ ] 6.1 Image understanding and indexing
- [ ] 6.2 Video transcription, frames and timestamp citations

### Phase 7 — Fine-tuning

- [ ] 7.1 Dataset generation
- [ ] 7.2 Colab training notebook
- [ ] 7.3 LocalProvider, model toggle and comparison evals

### Phase 8 — Agent

- [ ] 8.1 Function-calling agent loop with tools

### Phase 9 — Production hardening

- [ ] 9.1 Rate limits, cache, security headers, CORS, MIME sniffing, pagination
- [ ] 9.2 Admin page
- [ ] 9.3 Backend services coverage >= 80%

### Phase 10 — Ship

- [ ] 10.1 Production Dockerfiles + compose
- [ ] 10.2 GitHub Actions CI
- [ ] 10.3 Deploy on Render

### Phase 11 — Docs + demo

- [ ] 11.1 README
- [ ] 11.2 Architecture, API and runbook docs

## Log

<!-- Append new entries below, using the template in CLAUDE.md. -->

## 2026-12-12 — Phase 0.1: Monorepo structure + Makefile

**Built:** One repository holding a FastAPI backend and a React frontend. Both
start with `make dev`, and both have linting, strict type checks and tests.
There is no business logic yet.

**Files:**
- Root: `Makefile`, `.gitattributes`, `.gitignore` (changed), `NOTES.md` (changed)
- Backend: `backend/pyproject.toml`, `uv.lock`, `.python-version`, `README.md`,
  `src/app/main.py`, `src/app/py.typed`, `tests/test_main.py`, and an
  `__init__.py` in `app/` and in each layer: `api`, `services`, `repositories`,
  `models`, `schemas`, `core`, `llm`
- Frontend: `package.json`, `package-lock.json`, `vite.config.ts`,
  `eslint.config.js`, `tsconfig*.json`, `index.html`, `.gitignore`, `README.md`,
  `public/favicon.svg`, `src/main.tsx`, `src/App.tsx`, `src/App.test.tsx`,
  `src/index.css`, `src/test/setup.ts`
- Placeholders: `evals/README.md`, `finetune/README.md`, `docs/README.md`,
  `.github/.gitkeep`

**How it works:** `make dev` starts two servers. Uvicorn imports `app` from
`app/main.py` and serves the API on port 8000. Vite serves the React page on port
5173. Both reload when a file is saved. `create_app()` builds the API object, and
the tests call that same function to get their own copy of the app.

**Key concepts:**
- **App factory:** a function that builds the app. Each test gets a fresh app, so
  a change made in one test cannot leak into another.
- **ASGI:** the standard interface between an async Python web app and its server.
  FastAPI is the app, Uvicorn is the server. Because the interface is standard,
  tests can call the app in memory through `ASGITransport`, with no network port.
- **src layout:** code lives in `backend/src/app`, so Python can only import it
  once it is installed as a package. uv installs it in editable mode, so edits
  still apply at once.
- **Lockfiles:** `pyproject.toml` and `package.json` say which versions are
  allowed. `uv.lock` and `package-lock.json` record the exact versions installed,
  so every machine gets the same ones.
- **Static checks:** ruff finds style problems and likely bugs, and mypy checks
  types. Both work without running the code.

**Decisions:**
- **src layout**, not a flat `backend/app/`. With a flat layout, imports can work
  only because of the current folder, then fail inside Docker.
- **React 18 and ESLint**, not the React 19 and oxlint that the current Vite
  template generates, because our agreed stack names them.
- **TypeScript 6.0**, not 7.0, because typescript-eslint supports versions below
  6.1 only.
- **jsdom 29**, not 31, because versions 30 and up need Node 24.15 or later and
  this machine has 24.14.1.
- **Dependencies added only when a step needs them**, not all at once, so each one
  has a clear reason to be there.

**Commands:** from the repository root:
- `make install` installs everything from the lockfiles.
- `make dev` starts both servers. Ctrl+C stops them.
- `make lint` runs ruff, mypy, ESLint and the frontend build.
- `make test` runs pytest and Vitest.
- `make up` and `make down` need Phase 0.2. `make migrate` needs Phase 1.1.

**Interview Q&A:**
1. *Why use an app factory instead of one global app?* It gives each test an
   isolated app and lets configuration be passed in when the app is built. The
   module still exposes one `app` object, because Uvicorn needs something to import.
2. *Why a src layout?* It makes tests run against the installed package rather than
   whatever is in the current folder, so packaging mistakes show up early.
3. *Why split the backend into api, services, repositories and models?* Each layer
   has one job. Routes handle HTTP, services hold business rules, repositories run
   queries. I can test business rules without HTTP and change the database code
   without touching routes.

**Gotchas:**
- uv warns that `VIRTUAL_ENV` does not match when the old root `.venv` is active.
  It is harmless, because uv uses `backend/.venv` anyway. Run `deactivate` to
  remove the warning.
- uv may warn that it failed to hardlink files because its cache and the project
  can be on different drives. It copies the files instead, which is only slower.
- pytest-asyncio warned about an unset fixture loop scope. Fixed by setting
  `asyncio_default_fixture_loop_scope = "function"` in `pyproject.toml`.
- The API did not respond in the first scripted `make dev` test. The log folder for
  that test did not exist, so there were no logs and the cause is unconfirmed. After
  creating the folder, the next four `make dev` runs all worked.

## 2026-12-13 — Phase 0.2: Docker Compose stack

**Built:** One command, `make up`, starts five containers: PostgreSQL, Redis, the
API, a background worker and the frontend. A test job called `ping` proves that
work can be handed from one process to another through Redis. `make watch` copies
code edits into the running containers.

**Files:**
- Root: `docker-compose.yml`, `Makefile` (changed), `.env.example` (changed)
- Backend: `Dockerfile`, `.dockerignore`, `src/app/core/config.py`,
  `src/app/worker.py`, `pyproject.toml` and `uv.lock` (changed: arq,
  pydantic-settings), `tests/conftest.py`, `tests/test_config.py`,
  `tests/test_worker.py`, `tests/integration/test_worker_queue.py`
- Frontend: `Dockerfile`, `.dockerignore`

**How it works:** Each Dockerfile is a recipe for an image. Compose starts
containers from those images on one private network, where each service name works
as an address, such as `redis:6379`. Postgres and Redis start first. The API waits
until both are healthy, and the worker waits for Redis. For a job, the caller
writes the job to Redis, the worker picks it up, runs the function and writes the
result back to Redis, where the caller reads it.

**Key concepts:**
- **Image and container:** an image is a read-only template. A container is a
  running copy of it and can be thrown away.
- **Layer cache:** each Dockerfile step is saved. We copy the lockfile and install
  packages before copying our code, so a code edit does not reinstall packages.
- **Health check:** a command Docker repeats to ask "does this service work?". A
  process can be running and still be unable to answer.
- **Named volume:** storage that lives outside the container. `make down` deletes
  containers but keeps volumes. `docker compose down --volumes` deletes the data.
- **Job queue (Redis + arq):** slow work, such as indexing a PDF, is put in a queue
  so the API can answer at once. A separate worker process does the work.
- **Compose Watch:** `sync` copies a changed file, `sync+restart` also restarts the
  container, and `rebuild` builds a new image when a lockfile changes.
- **Port mapping:** `127.0.0.1:5433:5432` means port 5433 on this machine leads to
  port 5432 in the container, and only this machine can connect.
- **Typed settings:** `Settings` reads environment variables once and stops the app
  with a clear error if one is missing or invalid.

**Decisions:**
- **arq**, not Celery, because arq is built for async Python like our API.
- **Compose Watch**, not bind mounts. File change events from a Windows folder are
  unreliable inside Linux containers, and a mount would hide the image's packages.
- **Port 5433**, not 5432, because a PostgreSQL 18 service on this machine uses 5432.
- **Own volumes** (`documind_postgres_data`, `documind_redis_data`), not a shared
  database, so this project cannot damage another project's data.
- **Integration tests run only on request**, so `make test` works without Docker.
- **`127.0.0.1`**, not a longer arq timeout, for the `localhost` problem below. A
  longer timeout would still lose 2 seconds on each connection.

**Commands:**
- `make up` builds and starts everything, and waits until it is healthy.
- `docker compose ps` shows the state. `docker compose logs -f worker` follows a log.
- `make test-integration` sends a real `ping` job. It needs the stack running.
- `make watch` starts the stack with live code updates. Ctrl+C stops it.
- `make infra` starts only Postgres and Redis, for use with `make dev`.
- `make down` stops everything and keeps the data.

**Verified:**
- All five containers became healthy.
- `ping` returned `pong`. With the worker stopped, the job waited in Redis and ran
  18.65 s later when the worker came back.
- Watch: an API edit was live in about 3 s, the worker restarted and ran the edited
  job, and the frontend updated through Vite. Not tested: the `rebuild` rules.
- A Postgres row and a Redis key survived `make down` and `make up`.
- The existing PostgreSQL service, the `aichatbot-postgres` container and the
  details of the `insightvault-ai_pgdata` volume were the same before and after.

**Interview Q&A:**
1. *Why a separate worker instead of doing the work in the API?* Slow work would
   keep the user waiting and use up the API's capacity. With a queue the API answers
   at once, jobs wait if the worker is down, and workers can be scaled separately.
2. *What does `depends_on` with `service_healthy` add?* Plain `depends_on` only waits
   for the container to start. A database needs more time before it accepts
   connections, so we wait for its health check to pass.
3. *What happens to the data when a container is deleted?* Anything inside the
   container is lost. Data in a named volume stays, and a new container can use it.

**Gotchas:**
- **Damaged images after the Docker storage problem.** `docker images` listed all six,
  but two had damaged files. In `node:24-slim`, `npm ci` failed with
  `ERR_INVALID_PACKAGE_CONFIG`. In the `uv` image, the `uv` program was 0 bytes.
  Linux ran the empty file as an empty script and reported success, so the build
  passed and the containers failed later with code 127, "command not found".
- **Pulling again did not repair the Node image**, most likely because the build cache
  still held the damaged layers. We removed the image and today's cache entries by
  ID, then pulled again. `docker builder prune` would also have cleared the cache of
  another project.
- **`localhost` timed out on Windows.** It tries IPv6 (`::1`) first, and Windows takes
  about 2 s to give up, but arq waits 1 s per attempt. Use `127.0.0.1` in `.env` too.
