# DocuMind

[![CI](https://github.com/Nitesh0164/DocuMind/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Nitesh0164/DocuMind/actions/workflows/ci.yml)
![Python 3.11](https://img.shields.io/badge/python-3.11-blue)
![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688)
![React 18](https://img.shields.io/badge/frontend-React%2018%20%2B%20TypeScript-61dafb)
![Docker Compose](https://img.shields.io/badge/runs%20on-Docker%20Compose-2496ed)

DocuMind is a document assistant. You upload PDFs, images and short videos, and ask
questions about them. Every answer names its sources: the file and the page, the image, or
the second of the video. If your documents do not hold the answer, it says so instead of
guessing.

It is a portfolio project, built phase by phase with tests, evaluations and a real
deployment. This README says what works, how it was checked, and what is not done.

> **Status.** The app runs on a cloud server with HTTPS. The link is not published here
> yet. There is no demo video yet.

## Contents

- [What it does](#what-it-does)
- [Architecture](#architecture)
- [Technologies](#technologies)
- [Evaluation results](#evaluation-results)
- [Run it on your machine](#run-it-on-your-machine)
- [Testing](#testing)
- [Security](#security)
- [Deployment](#deployment)
- [Limitations](#limitations)
- [What was confirmed, and how](#what-was-confirmed-and-how)
- [Roadmap](#roadmap)
- [Repository layout and further reading](#repository-layout-and-further-reading)

## What it does

| Feature | What happens |
|---|---|
| Accounts | Register and log in with email and password. "Continue with Google" is optional. Roles: `user`, `admin`, and a read-only `demo` role |
| Upload | PDF, PNG, JPG and MP4, up to 20 MB. Videos up to 3 minutes, PDFs up to 500 pages, 50 documents per user. The page shows the status of each file live |
| PDFs | A background worker reads the text of each page, cuts it into passages and stores their embeddings |
| Images | A vision model describes the image. The description is indexed, and source cards show a thumbnail |
| Videos | ffmpeg cuts the video into parts of about 30 seconds. The speech is transcribed and distinct frames are described. The player jumps to the cited second |
| Chat | Answers are streamed word by word. Text without a citation is removed before it reaches you. Each answer shows its sources, its time and its cost |
| Refusal | If the passages do not hold the answer, the reply is one fixed sentence: "I could not find the answer in your documents." |
| Agent | Optional. The model may use four tools in up to five steps: search your documents, summarise a document, search the web, write a report. Its steps are shown live |
| Reports | The agent's report can be downloaded as a Markdown file |
| Chat history | Saved conversations, with their sources, also after a document was deleted |
| Delete | Deleting a document removes its row at once. A worker then removes the file and the vectors and checks that they are gone |
| Cost control | A daily spending limit per user and one for the whole server. A call that would pass a limit is refused before it is made |
| Admin page | Read-only: users, documents, cost per day, clean-ups. It shows no document text, no chat text and no file name |
| Local model | A fine-tuned Qwen2.5-1.5B can answer instead of OpenAI on a developer's machine. It did not pass the quality gate, so it is off for users |

## Architecture

### The running system

This is the production stack: `docker-compose.prod.yml`, with `docker-compose.demo.yml`
on top for HTTPS.

```mermaid
flowchart LR
    browser([Browser])

    subgraph server ["One Linux server, Docker Compose"]
        caddy["Caddy<br/>HTTPS, certificate"]
        nginx["nginx<br/>built React page,<br/>security headers"]
        api["API<br/>FastAPI"]
        worker["Worker<br/>arq"]
        subgraph data ["Network without a way out"]
            pg[("PostgreSQL<br/>users, documents,<br/>chats, usage")]
            redis[("Redis<br/>job queue, rate limits,<br/>answer cache")]
            chroma[("ChromaDB<br/>vectors")]
        end
        files[("Volume<br/>uploaded files")]
    end

    openai["OpenAI API"]
    tavily["Tavily web search"]

    browser -->|443| caddy
    caddy --> nginx
    nginx -->|"/api/*"| api
    api --> pg
    api --> redis
    api --> chroma
    api --> files
    redis -->|jobs| worker
    worker --> pg
    worker --> chroma
    worker --> files
    api --> openai
    worker --> openai
    api -.->|only the agent| tavily
```

Only Caddy has open ports. The database, Redis and ChromaDB have none, and their network
cannot reach the internet. Every container runs as a normal user with a read-only file
system.

### One question, step by step

```mermaid
sequenceDiagram
    actor User
    participant API
    participant Redis
    participant PG as PostgreSQL
    participant Chroma as ChromaDB
    participant LLM as OpenAI

    User->>API: POST /api/v1/chat (streamed answer)
    API->>Redis: rate limit of this user
    API->>Redis: same question about the same documents in the last hour?
    API->>PG: before each paid call, reserve its highest possible cost
    API->>LLM: embed the question
    API->>Chroma: 5 nearest passages of this user
    API->>PG: check that each passage belongs to a ready document of this user
    API->>LLM: system prompt + question + passages
    LLM-->>API: answer, piece by piece
    API-->>User: only text that carries a citation
    API->>PG: save question, answer, sources and the real cost
    API-->>User: last event with sources, time and cost
```

### The code

```
routes (app/api)  ->  services (app/services)  ->  repositories  ->  models (SQLAlchemy)
                          |
                          +-- app/llm          one interface, two providers: OpenAI and the local model
                          +-- app/ingestion    PDF, image and video readers, each in a process of its own
                          +-- app/vectorstore  ChromaDB behind an interface
                          +-- app/storage      uploaded files behind an interface (local disk)
                          +-- app/websearch    Tavily
```

- Routes never touch the database or a model. They call a service.
- Every request and response is a Pydantic schema. Every route is under `/api/v1`.
- Every query for documents is filtered by the owner.
- Every model call goes through `app/llm`: retries, a timeout, token and cost counting,
  optional tracing with Langfuse.
- All prompts are in `app/llm/prompts.py`, each with a version.
- Settings come from `app/core/config.py` only.
- Logs are JSON, with a request id on every line. Errors have one form:
  `{code, message, request_id}`.

More: [docs/architecture.md](docs/architecture.md) explains every part, with the tables
of the database. [docs/api.md](docs/api.md) lists every route.

## Technologies

| Area | Used |
|---|---|
| Backend | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, arq, structlog |
| Data | PostgreSQL 16, Redis 7, ChromaDB 1.5 |
| AI | OpenAI SDK: `gpt-6-luna` for answers and image descriptions, `text-embedding-3-small` for embeddings, `gpt-transcribe` for speech. LlamaIndex for cutting text into passages. Tavily for web search. Langfuse for traces (optional) |
| Files | PyMuPDF for PDFs, Pillow for images, ffmpeg for videos |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, shadcn/ui (Radix), TanStack Query, React Router |
| Quality | pytest, pytest-asyncio, pytest-cov, ruff, mypy (strict), pre-commit, ESLint, Vitest, Playwright |
| Operations | uv, Docker, Docker Compose, nginx, Caddy, GitHub Actions, Dependabot |
| Fine-tuning | Qwen2.5-1.5B-Instruct, QLoRA with Unsloth on a Colab T4, served by llama.cpp |

## Evaluation results

Every number here is from a file in [`evals/results/`](evals/results/).
[`evals/README.md`](evals/README.md) explains the method.

### Answers from documents

20 questions about three made-up PDFs (an employee handbook, a product manual, a security
policy). 15 have an answer in the documents and 5 do not. One run each, on 2026-12-16,
with `gpt-6-luna`.

| Measure | Baseline (5 passages) | Experiment (3 passages) |
|---|---|---|
| Correctness, judged 1 to 5 by a model | 4.53 | 4.47 |
| Good answers (score 4 or 5), of 15 | 14 | 13 |
| Answers that cite every expected page, of 15 | 14 | 13 |
| Expected pages among the passages found, of 15 | 14 | 13 |
| Right decision to answer or refuse, of 20 | 19 | 18 |
| Time to the full answer, median | 1653 ms | 1684 ms |
| Time to the full answer, 95th percentile | 3170 ms | 2471 ms |
| Recorded cost of the 20 answers | $0.0062 | $0.0042 |

Five passages stayed the default: with three, one answer lost a point and its citation, and
one question that should be refused was answered.

Read these numbers with care:

- 20 questions and one run are a small sample.
- The judge is the same model that wrote the answers.
- "Cites every expected page" does not prove that each cited sentence is supported by its
  source. See [Limitations](#limitations).

### The agent

Five real runs on 2026-12-19, one per case, each checked by hand
(`2026-12-19-agent-manual.json`): 3 passed, 1 passed with a note, 1 was partial (one of
two deadlines was missing from the answer), none failed. The slowest run took 7.49
seconds. The five runs cost $0.0024 as recorded by the app. One run per case shows that a
case can work, not how often it does.

### The fine-tuned model

| On 40 test questions (`2026-12-18-finetune-test.json`) | Before training | After training |
|---|---|---|
| Right citations, of 32 answerable questions | 0 | 21 |
| Right refusals, of 8 unanswerable questions | 1 | 6 |
| False refusals, of 32 answerable questions | 0 | 2 |

Training taught the model the form of a cited answer. A reading of all 40 answers found
that the facts got worse ([model card](finetune/MODEL_CARD.md)). Inside the app, the
evaluation stopped after 8 of 20 questions because the model was too slow on a laptop
CPU. Of those 8, it had 4 good answers where `gpt-6-luna` had 8. **The gate was not
passed, and the model is switched off for users.** It stays in the repository as a
finished experiment.

## Run it on your machine

You need Docker with Compose, [uv](https://docs.astral.sh/uv/), Node 24, `make`, and an
OpenAI API key. Asking questions and uploading files costs a little money on that key.
The default limit is $0.025 per user per day.

```bash
cp .env.example .env     # then set OPENAI_API_KEY and JWT_SECRET in .env
make install             # Python and npm packages, and the Git hook
make up                  # builds and starts six containers, waits until they are healthy
make migrate             # creates the tables
```

Then open <http://localhost:5173> and register. The API describes itself at
<http://localhost:8000/api/v1/docs>.

- Three sample PDFs are in `sample_data/`.
- `make down` stops everything and keeps the data. `make help` lists all targets.
- The agent, the web search, Google sign-in and the local model are off by default.
  `.env.example` explains each switch. [docs/google-sign-in.md](docs/google-sign-in.md)
  and [finetune/README.md](finetune/README.md) have the steps for the last two.
- To make yourself an admin:
  `docker compose exec api python -m app.manage create-account --email you@example.com --name "You" --role admin`

## Testing

```bash
make lint          # ruff, ruff format --check, mypy (strict), ESLint, frontend build
make test          # tests that need no Docker, with coverage
make test-all      # every test, with the coverage of each service file. Needs `make up`
npm --prefix frontend run test:e2e    # Playwright, with a made-up backend
```

No test calls OpenAI, Tavily or Google. They are replaced by stand-ins, and CI has no API
key.

GitHub Actions runs all of this on every pull request and on every push to `main`. The
check "CI passed" is required before a merge. Numbers of run 50725199160 on `main`
(2026-12-21):

| Job | What it runs | Result |
|---|---|---|
| Backend lint, format, types | ruff, mypy strict | clean, 246 source files |
| Backend tests and coverage | Unit tests, then integration tests against PostgreSQL, Redis, ChromaDB, the API and the worker in Docker | 2275 unit tests (81.97% coverage alone), 541 integration tests, 98.05% together. All 37 service files at 80% or more |
| Frontend lint, tests, build | ESLint, Vitest, `tsc`, `vite build` | 295 tests in 16 files |
| Frontend in a real browser | Playwright with Chrome | 42 tests |
| Production images | Builds the production images, checks nginx with a stand-in API, starts the whole production stack and asks it | 33 nginx checks and the smoke check passed |

A second workflow, started by hand, builds and starts the same stack on an ARM machine.
It passed on 2026-12-21 (run 50725324353).

What the tests cannot show is in
[What was confirmed, and how](#what-was-confirmed-and-how).

## Security

Built and covered by tests:

- **Passwords and tokens.** Passwords are hashed with Argon2 and must have at least 9
  characters. A login gives a short access token (15 minutes) and a refresh token
  (7 days), both signed.
- **Google sign-in.** The Google token is fully checked on the server (signature,
  audience, issuer, dates, verified email). A one-time nonce stops a replay. Accounts are
  matched by Google's account number, never by email.
- **Each user sees only their own data.** Every document query carries the owner. The
  vector search is filtered by owner, and each hit is checked against PostgreSQL again.
- **Rate limits** on every route, counted in Redis: for example 5 logins per minute from
  one address, 10 logins per 15 minutes to one account, 20 questions per minute per user.
  A route that changes something answers 503 if Redis is down, instead of running without
  a limit.
- **Spending limits.** The highest possible cost of a call is reserved before the call. A
  per-user limit and a limit for the whole server are held even when calls arrive at the
  same moment.
- **Uploads.** The type is decided by the first bytes of the file, not by its name. PDFs,
  images and videos are opened in separate processes with limits on memory, time and file
  writes, so a hostile file cannot take the API down.
- **Text from documents and web pages is data, not commands.** Only cited text of an
  answer is shown. A tool call of the agent is checked like input from a stranger. The
  report is written by code from checked findings, so the model cannot invent a source.
- **Browser.** A strict Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`,
  HSTS behind HTTPS, and no open CORS: the page and the API share one address in
  production.
- **Containers.** Not root, read-only file system, all capabilities dropped, memory and
  process limits, secrets as files and not as environment variables, images pinned by
  checksum, data services on a network without a way out.
- **Proxy chain.** Each proxy believes only the address of the proxy directly in front of
  it, so a visitor cannot choose the address that the rate limits count.
- **CI.** No secrets, a read-only token, actions pinned by commit checksum.
- **The admin page is read-only** and shows no content of users.

Not built, or not checked:

- No password reset and no confirmation of the email address.
- No logout on the server: a token stays valid until it ends. The refresh token is kept
  in the browser's storage.
- **A user cannot delete their account.** See [Limitations](#limitations).
- No alerts when a container is unhealthy or the disk is full.
- Nobody outside the project has reviewed or attacked it. No penetration test.

More: [docs/deployment.md](docs/deployment.md).

## Deployment

The app runs as the production Compose stack on one cloud server:

| | |
|---|---|
| Host | Microsoft Azure, an "Azure for Students" subscription |
| Machine | Ubuntu 24.04, 2 vCPU, 4 GB memory, 2 GB swap |
| Stack | `docker-compose.prod.yml` + `docker-compose.demo.yml`: seven long-running containers (Caddy, nginx, API, worker, PostgreSQL, Redis, ChromaDB) and one that applies the migrations and ends |
| HTTPS | Caddy with a certificate from Let's Encrypt, for a free DuckDNS name. No domain was bought |
| Switched on | Registration, Google sign-in, the agent, web search |

**This hosting is not free for ever.** The server is paid from the credit of the student
subscription. When the credit is used up or the subscription ends, Azure switches the
server off unless it is moved to a paid plan. OpenAI calls are paid from the owner's own
key, inside the daily limits of the app. Web searches count against the owner's Tavily
plan.

Nothing is deployed automatically. An update is `git pull`, a build and a restart on the
server, by hand.

- [docs/demo-server.md](docs/demo-server.md): the server step by step, and what was
  checked on it.
- [docs/deployment.md](docs/deployment.md): the production stack, secrets, backup and
  restore, and the list of open points.
- [docs/runbook.md](docs/runbook.md): the daily work on the server: update, accounts,
  keys, logs, and what to do when something is wrong.

## Limitations

- **Reports are Markdown only.** The download is a `.md` file. There is no PDF export.
- **Each question stands alone.** The model gets the question and the passages found for
  it, not the earlier turns of the conversation. A follow-up such as "and what about the
  second one?" does not work. Ask complete questions.
- **Citation accuracy is not verified in detail.** The app removes text that has no
  citation, and the evaluation counts whether the expected pages were cited. Nobody has
  checked, answer by answer and on a large set, that each cited sentence is really
  supported by its source. In the agent runs, one cited web page could not be read at all.
- **The evaluation is small.** 20 questions on three made-up PDFs, one run, judged by a
  model. Images, videos and the agent have no scored evaluation, only single runs checked
  by hand.
- **Users cannot delete their account.** A user can delete each document, but not the
  account itself. The owner can close an account by hand. This must be built before the
  app is offered to the public in earnest.
- **The hosting depends on student credit.** See [Deployment](#deployment).
- **One server, no spare.** No monitoring, no alerts, and backups stay on the same
  machine unless the owner copies them away.
- **Scanned PDFs are not read.** A PDF without a text layer ends as "no text". There is
  no OCR.
- **Small files only.** 20 MB per file, 3 minutes per video, MP4 only.
- **English.** The prompts, the sample data and the evaluation are English. Other
  languages were not tested.
- **The local model is an experiment.** It failed the quality gate and is not part of the
  deployment.
- **No licence file yet.** Until the owner adds one, the code is published for reading.

## What was confirmed, and how

Four kinds of evidence, from strong to weak for "does it work for a real visitor":

- **Server, by hand**: the owner tried it on the deployed server (2026-12-21).
- **Server, from outside**: read-only requests to the public address (2026-12-21).
- **Development, by hand**: tried with the real models on a developer's machine, recorded
  in [NOTES.md](NOTES.md) or `evals/results/`.
- **Automated**: tests in CI, with stand-ins for OpenAI, Tavily and Google.

| Feature | Automated | Development, by hand | Deployed server |
|---|---|---|---|
| All seven long-running containers healthy | yes (CI starts the stack) | yes | **Confirmed by hand** |
| HTTPS, redirect from HTTP, HSTS, page headers | yes | with a self-signed certificate | **Confirmed from outside**: real certificate, 308 redirect, HSTS and CSP present |
| Health of API, database and Redis | yes | yes | **Confirmed from outside** |
| API docs closed, no data without a login | yes | yes | **Confirmed from outside**: 404 and 401 |
| Upload and processing of documents | yes | yes | **Confirmed by hand** |
| Questions answered from documents, with sources | yes | yes (evaluation above) | **Confirmed by hand** |
| Images | yes | yes, one real image | **Confirmed by hand** |
| Agent and its report | yes | yes, five real runs | **Confirmed by hand** (report generation) |
| Registration with email and password | yes | yes | Switched on. A hand test is not recorded |
| Google sign-in | yes, with made-up tokens | Page and routes only. A login with a real Google account is not recorded | Switched on. A hand test is not recorded |
| Web search of the agent | yes | yes, one real search | Switched on. A hand test is not recorded |
| Videos | yes | yes, one real video | **Not verified** |
| Deleting a document and its clean-up | yes | yes, one document | **Not verified** |
| Chat history | yes | yes | **Not verified** |
| Admin page | yes | With made-up numbers only | **Not verified** |
| Spending limits refusing a real call | yes, also for calls at the same moment | No real call was ever pushed to a limit | **Not verified** |
| Rate limits counting the real address of a visitor | yes (nginx with a stand-in API) | nginx to API: yes. Through Caddy: not possible on Docker Desktop | **Not verified** |
| Backup and restore | no: CI does not run the scripts | yes, with throwaway data | **Not verified** |
| Read-only demo role and its separate chats | yes | yes, with a made-up key | Not used: registration is open instead |
| Local fine-tuned model | yes | Evaluation incomplete, gate not passed | Not deployed |

"Confirmed by hand" on the server means the owner used the feature and it worked. It was
not measured and not repeated.

## Roadmap

In rough order of importance:

1. Let users delete their account and all their data.
2. Use the earlier turns of a conversation when a follow-up question needs them.
3. Check citations by hand on a larger set, and add a measure for "the cited passage
   supports the sentence".
4. Hand tests of the remaining features on the server, starting with videos and Google
   sign-in.
5. Alerts for unhealthy containers and a full disk, and backups copied off the machine.
6. PDF export of reports.
7. Scored evaluations for images, videos and the agent.
8. A demo video.

## Repository layout and further reading

```
backend/     FastAPI app (src/app), migrations, tests, tools
frontend/    React app (src), nginx configuration, Playwright tests (e2e)
evals/       questions, the runner, results
finetune/    dataset tools, notebooks, model card
sample_data/ three made-up PDFs and their sources
deploy/      Caddy and ChromaDB images, backup, restore and smoke scripts
docs/        guides
```

| File | What it holds |
|---|---|
| [PLAN.md](PLAN.md) | The phases of the project |
| [NOTES.md](NOTES.md) | The build diary: what each step built, why, and what went wrong |
| [docs/architecture.md](docs/architecture.md) | How every part works: database, logins, ingestion, RAG, agent, cost controls, and the limitations |
| [docs/api.md](docs/api.md) | Every route, the error codes, the rate limits and the events of the answer stream |
| [docs/runbook.md](docs/runbook.md) | Running the server: update, accounts, keys, backup, logs, troubleshooting |
| [docs/deployment.md](docs/deployment.md) | The production stack and its open points |
| [docs/demo-server.md](docs/demo-server.md) | The server on Azure |
| [docs/data-lifecycle.md](docs/data-lifecycle.md) | What must be removed when a document or a user is deleted |
| [docs/google-sign-in.md](docs/google-sign-in.md) | Google sign-in |
| [evals/README.md](evals/README.md) | The evaluation method and the agent runs |
| [finetune/README.md](finetune/README.md), [finetune/MODEL_CARD.md](finetune/MODEL_CARD.md) | The fine-tuning experiment and its limits |
