# Architecture

How DocuMind is built, part by part. Everything here was read from the code as it is on
`main`. Each part names the files to open if you want to check it.

Other guides: [api.md](api.md) has every route, [runbook.md](runbook.md) is for running
and repairing the server, [deployment.md](deployment.md) has the containers in detail.

- [1. The system at a glance](#1-the-system-at-a-glance)
- [2. The backend code](#2-the-backend-code)
- [3. The database](#3-the-database)
- [4. Accounts and logins](#4-accounts-and-logins)
- [5. From an upload to a searchable document](#5-from-an-upload-to-a-searchable-document)
- [6. Images and videos](#6-images-and-videos)
- [7. Answering a question (RAG)](#7-answering-a-question-rag)
- [8. The agent](#8-the-agent)
- [9. The model layer](#9-the-model-layer)
- [10. Cost controls](#10-cost-controls)
- [11. Rate limits](#11-rate-limits)
- [12. Deleting a document](#12-deleting-a-document)
- [13. The frontend](#13-the-frontend)
- [14. Deployment](#14-deployment)
- [15. Security, in one table](#15-security-in-one-table)
- [16. Limitations](#16-limitations)

## 1. The system at a glance

```mermaid
flowchart LR
    browser([Browser])

    subgraph server ["One Linux server, Docker Compose"]
        caddy["Caddy<br/>HTTPS"]
        nginx["nginx<br/>React page, headers"]
        api["API<br/>FastAPI + Uvicorn"]
        worker["Worker<br/>arq"]
        pg[("PostgreSQL")]
        redis[("Redis")]
        chroma[("ChromaDB")]
        files[("Uploaded files")]
    end

    openai["OpenAI"]
    tavily["Tavily"]
    google["Google"]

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
    api -.-> tavily
    api -.-> google
```

Two processes run the same Python package, `backend/src/app`:

| Process | Started as | What it does |
|---|---|---|
| API | `uvicorn app.main:app` | Answers every request. Logins, uploads, questions, the agent, the admin page |
| Worker | `arq app.worker.WorkerSettings` | Everything slow that nobody waits for: reading files, embeddings, descriptions of images and videos, clean-up after deletions |

Four stores, and what each one is the truth for:

| Store | Holds | Is it the truth? |
|---|---|---|
| PostgreSQL | Users, documents, chunk positions, chats, usage and cost | **Yes, for everything.** It decides who owns what and which index counts |
| ChromaDB | The text of each chunk and its vector | No. Every hit is checked against PostgreSQL before it is used |
| File storage | The uploaded files and image thumbnails | The bytes only. The row in PostgreSQL says whose they are |
| Redis | The job queue, rate-limit counters, pointers of the answer cache, one-time values of the Google login, the heartbeat of the worker | No. It can be emptied: the app builds everything again |

The dotted lines are optional: Tavily is used only by the agent's web search, Google only
for "Continue with Google". Langfuse (not drawn) receives traces if two keys are set.

## 2. The backend code

```
backend/src/app/
  main.py            builds the app: middleware, routes, and every service at startup
  worker.py          the jobs and timers of the worker
  manage.py          the owner's commands: accounts and sample documents
  api/               routes, dependencies, rate-limit rules, upload and stream helpers
  schemas/           Pydantic models of every request and response
  services/          the logic. One file per topic, services/agent/ for the agent
  repositories/      every SQL query. One file per table group
  models/            the tables (SQLAlchemy)
  llm/               providers, prices, prompts, tracing
  ingestion/         programs that open PDFs, images and videos
  vectorstore/       the only code that talks to ChromaDB
  storage/           the only code that touches uploaded files
  websearch/         the only code that talks to Tavily
  core/              settings, logging, security, middleware, rate limiter, errors
```

### The layers

```
route  ->  service  ->  repository  ->  model
```

- A **route** checks who is calling and how often, and hands the work to a service. It
  never runs a query and never calls a model.
- A **service** holds the rules. It raises errors of its own (`AppError` and subclasses)
  and knows nothing about HTTP.
- A **repository** holds the SQL. Every method that reads documents, chunks or chats
  takes the ID of the owner and puts it into the query.
- Settings come from one place, `core/config.py`. Production reads secrets from files in
  `/run/secrets` through the same class.

### What a request passes through

In this order (`main.py`, `core/middleware.py`):

1. `SecurityHeadersMiddleware`: adds the security headers to every answer, also to errors
   and streams.
2. `CORSMiddleware`: only if `CORS_ORIGINS` is set. In production it is empty, because
   the page and the API share one address.
3. `RequestContextMiddleware`: gives the request an ID, binds it to every log line,
   logs `request_finished`, and turns a crash into a clean 500.
4. `BodySizeLimitMiddleware`: 1 MB for everything, the upload limit plus 64 KB for
   `POST /documents`.
5. The route's **rate-limit dependency**. It runs before the user is loaded, so a request
   over the limit costs no database query.
6. The **login dependency**, then the route, then the service.

### Errors

Every error leaves the API in one form (`core/exceptions.py`):

```json
{"code": "document_not_found", "message": "Document not found", "request_id": "5f0c..."}
```

`message` is written for the user and never holds internal details. `request_id` finds
the log lines of that request. [api.md](api.md#errors) lists every code.

### Logs

JSON, one object per line, from both processes (`core/logging.py`). Each line has
`event`, `level`, `timestamp` and `logger`. Lines of a request carry `request_id`. Lines
of a worker job carry `job_id`, `document_id` and the `request_id` of the upload or
delete that caused the job. Lines of one answer carry `execution_id`, the same value that
marks its rows in `usage_logs`. Paths are logged without their query string. Passwords,
tokens, questions, answers and document text are not logged.

## 3. The database

PostgreSQL 16, through SQLAlchemy 2 (async) and asyncpg. Alembic applies the migrations.
The models are in `backend/src/app/models/`.

```mermaid
erDiagram
    users ||--o{ documents : owns
    users ||--o{ chat_sessions : has
    users |o--o{ usage_logs : "caused (kept when the user goes)"
    documents ||--o{ chunks : "is cut into"
    documents ||--o{ media_texts : "has paid texts"
    chat_sessions ||--o{ messages : holds

    users {
        uuid id PK
        string email UK
        string full_name
        string password_hash "null for Google accounts"
        string google_sub UK "null without Google"
        string role "user, admin, demo"
        bool is_active
    }
    documents {
        uuid id PK
        uuid owner_id FK
        string filename
        string type "pdf, image, video"
        bigint size_bytes
        string file_hash "SHA-256"
        string storage_key UK
        string status "queued, processing, ready, failed"
        string error_message
        int attempts
        uuid claim_id "the valid index in ChromaDB"
        datetime claimed_until
    }
    chunks {
        uuid id PK "the same ID as in ChromaDB"
        uuid document_id FK
        int position
        string type
        int page "PDFs"
        float start_seconds "videos"
        float end_seconds "videos"
        int token_count
    }
    media_texts {
        uuid id PK
        uuid document_id FK
        string input_hash
        string model
        string prompt "name and version"
        text content
    }
    chat_sessions {
        uuid id PK
        uuid user_id FK
        uuid visitor_id "only for demo accounts"
        string title
    }
    messages {
        uuid id PK
        uuid session_id FK
        bigint sequence
        string role "user, assistant"
        text content
        jsonb sources
        string model
        jsonb steps "only answers of the agent"
        bool text_removed
    }
    usage_logs {
        uuid id PK
        uuid user_id FK "set to null when the user is deleted"
        string operation
        string provider
        string model
        int input_tokens
        int output_tokens
        numeric audio_seconds
        numeric cost_usd "12 digits, 8 after the point"
        bool is_estimate
        int latency_ms
        string request_id
    }
    document_deletions {
        uuid id PK
        uuid document_id UK "no foreign key on purpose"
        uuid owner_id
        string storage_key
        string status "pending, confirming, verified, failed"
        int attempts
        string last_error
        int checks
        datetime next_attempt_at
    }
```

### What is worth knowing about each table

| Table | Notes |
|---|---|
| `users` | `email` is stored in lowercase, and a rule of the database enforces it. An account needs a password or a Google account, or both. Google accounts are found by `google_sub`, never by email |
| `documents` | The same user cannot upload the same file twice: `(owner_id, file_hash)` is unique. `claim_id` names the attempt of the worker that owns the document now. Once the status is `ready`, it names the valid index in ChromaDB |
| `chunks` | Holds **no text**. The text lives only in ChromaDB, under the same ID. A row says where a chunk came from: page, or start and end second. It has no owner column: queries join `documents` |
| `media_texts` | Texts that a model wrote and that cost money: image descriptions, the speech and the picture descriptions of video parts, summaries of the agent. Saved the moment they arrive, so a second attempt does not buy them again |
| `chat_sessions` | `visitor_id` is NULL for normal accounts. For the shared `demo` role it is the random number of one login, so two people with the same password do not see each other's chats |
| `messages` | `sources` keeps the citations as they were when the answer was written. They stay when the document is deleted. Sorted by `sequence`, not by time: a question and its answer are saved in one transaction and get the same time |
| `usage_logs` | One row per model call that cost money or may have, and one per cached answer (cost 0). The source of every cost number in the app. Rows stay when a user is deleted |
| `document_deletions` | What a deleted document may still have outside PostgreSQL. No foreign keys: the row must outlive the document. See [section 12](#12-deleting-a-document) |

Enums are stored as text with a CHECK rule, not as PostgreSQL ENUM types, because those
are awkward to change. Every constraint has a predictable name (`uq_users_email`,
`ck_users_role`), so a migration can change it later.

### Migrations

Twelve files in `backend/migrations/versions/`, from `20261213_1532_create_initial_tables`
to `20261221_0900_add_demo_role_and_visitors`. In production the container `migrate` runs
`alembic upgrade head` before the API and the worker start. If it fails, they never
start, so new code never runs on old tables.

## 4. Accounts and logins

Files: `core/security.py`, `services/auth.py`, `api/dependencies.py`,
`services/google_*.py`.

### Passwords

Argon2id, with 19 MiB of memory and 2 rounds (the minimum that OWASP recommends: the
library's default of 64 MiB per login is too much for a small server). At least 9 and at
most 128 characters. Hashing runs in a thread, so it does not block other requests.

A wrong email, a wrong password, a closed account and an account without a password all
get the same answer and take about the same time: a hash is always checked, also for an
email that does not exist. So the login does not reveal which emails have an account.

### Tokens

A login returns two JWTs, signed with HS256 and `JWT_SECRET`:

| Token | Lives | Used for |
|---|---|---|
| Access | 15 minutes (`ACCESS_TOKEN_MINUTES`) | Sent as `Authorization: Bearer ...` with every request |
| Refresh | 7 days (`REFRESH_TOKEN_DAYS`) | Only for `POST /auth/refresh`, which returns a new access token |

- A refresh does **not** return a new refresh token. So a stolen one cannot be renewed
  for ever, and after 7 days the user logs in again.
- The algorithm is fixed in the code. A token that names another one is refused.
- A token holds the user ID, its type and two dates. It holds **no role**. On every
  request the user is read from the database, so a changed role or a closed account
  (`is_active = false`) takes effect at once.
- Nothing is stored about tokens on the server. There is no logout route and no list of
  revoked tokens: the browser forgets its tokens, and they end by themselves.
- In the browser the refresh token is kept in the session storage of the tab, which is
  empty after the tab is closed. The access token lives only in memory
  (`frontend/src/api/session.ts`).

### Roles

| Role | Can do | Made by |
|---|---|---|
| `user` | Everything with their own documents and chats | Registration, or a first login with Google |
| `admin` | The same, plus the read-only admin routes, plus an experimental local model if one is switched on | Only `python -m app.manage create-account --role admin` |
| `demo` | Read, search, ask, summarise. Upload and delete answer 403 `demo_read_only` | Only `app.manage` |

Permissions are FastAPI dependencies: `CurrentUser`, `AdminUser`, `FullUser` (not demo).
A hidden button in the page is only comfort. The server decides.

**The demo role and visitors.** A demo account is meant to be shared. Each login to it
gets a random visitor number, written into both tokens as the claim `vis`. Chats are
saved with it and every chat query filters by it. A token of a demo account without the
number is refused. A worker removes the chats of a visitor 7 days and 15 minutes after
their last use, when every token of that login has ended.

**Closed registration.** With `REGISTRATION_ENABLED=false`, `POST /auth/register` and a
first login with Google answer 403 `registration_closed`. Accounts are then made with
`app.manage` only.

### Google sign-in

Optional (`GOOGLE_AUTH_ENABLED`). Without it the two Google routes answer 404.

1. The page asks `POST /auth/google/nonce` and gets a `nonce` and a `secret`. Redis keeps
   them for 10 minutes.
2. Google's own script shows the popup and gives the page an ID token that contains the
   nonce.
3. The page sends the token and the secret to `POST /auth/google`.
4. The server checks the token completely: signature (RS256, with Google's public keys),
   audience, issuer, dates, verified email. Then it uses up the nonce, which works once
   and only with the right secret. Then it finds the account by Google's account number.

A Google account that is new gets a new account, but only if its email is free. If the
email belongs to a password account, nothing is linked and the answer is 409
`account_exists`: the two could be different people. Both ways to log in end in exactly
the same two tokens. More: [google-sign-in.md](google-sign-in.md).

### The owner's commands

`python -m app.manage` runs inside the API container: `create-account`, `set-password`,
`set-active`, `seed`. A password is never an argument. It is typed without being shown.

## 5. From an upload to a searchable document

Files: `api/uploads.py`, `services/documents.py`, `services/file_validation.py`,
`services/ingestion.py`, `ingestion/`, `vectorstore/chroma.py`.

```mermaid
sequenceDiagram
    actor User
    participant API
    participant Files as File storage
    participant PG as PostgreSQL
    participant Redis
    participant Worker
    participant OpenAI
    participant Chroma as ChromaDB

    User->>API: POST /documents (one file)
    API->>API: size, type by first bytes, video length
    API->>PG: same file of this user already there?
    API->>PG: announce the file (document_deletions)
    API->>Files: save the file
    API->>PG: save the document as queued, take the announcement back
    API->>Redis: job ingest_document
    API-->>User: 201 with status queued
    Redis->>Worker: job
    Worker->>PG: claim the document (status processing)
    Worker->>Files: load the file
    Worker->>Worker: read and cut into chunks, in a separate process
    Worker->>OpenAI: embeddings, 100 chunks per request
    Worker->>Chroma: save text and vectors under the ID of the claim
    Worker->>PG: one transaction - chunk rows and status ready
    User->>API: GET /documents (the page asks again while something is not ready)
```

### In the API

1. **Login and rate limit first.** The body is read only after both have passed.
   FastAPI's own `UploadFile` is not used, because it would read the whole body before
   the login is checked.
2. **Size.** The middleware counts the bytes: `MAX_UPLOAD_MB` (20) plus room for the form.
3. **Type.** Decided by the first bytes of the file. The file name must fit the type
   (`.pdf`, `.png`, `.jpg`/`.jpeg`, `.mp4`). The API itself never parses a file: a
   damaged or hostile file could crash it.
4. **Videos** are measured by `ffprobe`, a separate program with a time limit, and
   refused if longer than `MAX_VIDEO_SECONDS` (180).
5. **The same file again.** The SHA-256 of the bytes is compared with the user's
   documents. If it is there, the answer is 200 with the existing document, and nothing
   is paid again. If that document had failed, it is queued again.
6. **The limit** of `MAX_DOCUMENTS_PER_USER` (50) is checked.
7. **Saved in an order that cannot leave a lost file.** A row in `document_deletions`
   announces the file, then the file is saved, then one transaction saves the document
   and takes the announcement back. If the upload dies in between, a worker removes the
   file.

The storage key is `<owner id>/<document id>`. The user's file name is never part of a
path.

### In the worker

A worker can crash at any moment, and two workers can get the same job. The steps are
built for that (`services/ingestion.py`):

1. **Claim.** The document row is locked, gets a new `claim_id` and the status
   `processing`. The claim lasts 6 minutes, an attempt at most 5. Only the worker that
   knows the current claim may change the document.
2. **Read the file in a separate process** with limits on memory (1 GB), CPU time and
   file writes. PDFs: PyMuPDF reads the text of each page, and LlamaIndex's
   `SentenceSplitter` cuts it into chunks of 512 tokens with 64 tokens of overlap. A
   chunk never crosses a page, so a citation can name one page.
3. **Embeddings.** `text-embedding-3-small`, 100 chunks per request. Before the first
   request, the whole cost is compared with what the user may still spend today.
4. **Each batch is saved at once** in ChromaDB, under an index whose ID is the claim. A
   later attempt finds these vectors and copies them instead of buying them again.
   Equal texts in one document share one vector.
5. **Check.** The index in ChromaDB is read back: every chunk must be there.
6. **One transaction** checks the claim once more, saves the `chunks` rows and sets
   `ready`. Until here nobody can see the result. After it nothing can change it.
7. The indexes of earlier attempts are deleted.

ChromaDB cannot check a condition while it writes. That is why every attempt writes
under its own index and PostgreSQL decides which one counts.

### When it goes wrong

| What happened | Result |
|---|---|
| The file cannot be read (damaged, no text, too many pages) | `failed`, with a message for the user. No retry |
| OpenAI or ChromaDB did not answer | Back to `queued`. Up to 3 attempts, after 30 seconds and then 2 minutes |
| The key is wrong, or OpenAI refuses the request | `failed` at once: the next attempt would fail too |
| The user's daily limit does not cover it | `failed`: "Your daily limit does not cover this document. Upload it again after 00:00 UTC." |
| The worker crashed | The claim ends by itself. A timer queues waiting documents again every minute |
| The worker is shutting down | Back to `queued`, and the attempt does not count |
| The document was deleted meanwhile | The attempt stops and changes nothing |

A `failed` document is started again by uploading the same file again.

## 6. Images and videos

Files: `ingestion/convert_image.py`, `ingestion/convert_video.py`,
`services/image_description.py`, `services/video_description.py`,
`services/transcription.py`, `services/media_texts.py`.

The idea is the same for both: **turn the file into text, then treat the text like a
PDF passage.** The search and the answer never see pixels or sound.

### Images (PNG, JPG)

1. Pillow opens the image in a separate process. At most 64 million pixels, so a small
   file cannot unpack into gigabytes.
2. Two copies are made: one for the model (longest side 1536 px) and a JPEG thumbnail
   (480 px), which is saved in the storage.
3. `gpt-6-luna` gets the copy and the prompt `describe_image@1`. It must answer in a
   fixed form: a description of at most 150 words, and all visible text word for word.
   The prompt forbids naming people and following text inside the image.
4. The description is saved in `media_texts` at once and becomes **one chunk**.

### Videos (MP4, up to 3 minutes)

1. `ffmpeg` cuts the video into parts of about 30 seconds, in a separate process with an
   empty environment. For each part: its sound, and one picture every 5 seconds.
   Pictures that look like an earlier one are left out.
2. Before anything is bought, the cost of all missing texts is compared with the user's
   budget for the day.
3. For each part, one after the other: `gpt-transcribe` writes what is said, then
   `gpt-6-luna` describes the pictures with `describe_video@1`. Each text is saved in
   `media_texts` the moment it arrives.
4. Each part becomes **one chunk** with `start_seconds` and `end_seconds`.

The speech model does not say when a word was spoken. The times come from the cut, so a
citation is exact to about 30 seconds. The player in the page jumps to the start of the
cited part.

One after the other, not side by side: parallel calls would all need their reservation
at the same moment, and a user's daily limit is too small for that.

## 7. Answering a question (RAG)

Files: `services/chat.py`, `services/retrieval.py`, `services/citations.py`,
`services/answer_cache.py`, `llm/prompts.py`, `api/event_stream.py`.

```mermaid
sequenceDiagram
    actor User
    participant API
    participant Redis
    participant PG as PostgreSQL
    participant Chroma as ChromaDB
    participant LLM as OpenAI

    User->>API: POST /chat
    API->>Redis: rate limit (20 questions a minute)
    API->>PG: who is this, and is the conversation theirs?
    API->>PG: the valid index of each ready document
    API->>Redis: an answer to this exact question about these exact documents?
    Note over API,Redis: Found - saved answer is sent again, nothing is paid
    API->>LLM: embed the question (cost reserved first)
    API->>Chroma: 10 nearest chunks of this owner, in these indexes
    API->>PG: which of them belong to a ready document of this owner?
    API->>LLM: rules + JSON with the 5 best passages and the question
    LLM-->>API: answer, piece by piece
    API-->>User: event text - only text with a valid citation
    API->>PG: save question and answer in one transaction
    API->>PG: read what this answer cost
    API-->>User: event done - sources, cost, model
    API->>Redis: remember the answer for one hour
```

### Finding passages

- The question is embedded with the same model as the documents.
- ChromaDB is asked for the 10 nearest chunks, filtered by the owner and by the list of
  valid indexes. Five are the answer, five are spare.
- **PostgreSQL confirms every hit**: the chunk must belong to a `ready` document of this
  user. What it does not confirm is dropped, and the best 5 stay (`TOP_K = 5`).
- With no ready document, nothing is embedded and nothing is paid.
- The passages are limited to 40,000 bytes together.

There is no lower limit for similarity and no reranking. The five nearest chunks are
used, however near they are.

### The prompt

Two messages. The system message is the prompt `answer@1`. The user message is one JSON
object:

```json
{"passages": [{"number": 1, "text": "..."}, {"number": 2, "text": "..."}], "question": "..."}
```

JSON quotes each text and escapes what is inside it. So a passage cannot pretend to be
the question or a new message. The rules tell the model to use only the passages, to end
every sentence that states a fact with `[1]`, to answer exactly `NO_ANSWER` if the
passages do not hold the answer, and to treat text inside passages as data.

**No earlier turn of the conversation is sent.** Every question is answered alone.

### The citation filter

The answer is streamed, but not straight through. `CitationFilter` holds text back until
a valid citation follows it:

- Text is released up to and including each `[n]` whose number names a passage that was
  sent.
- A number that names no passage is removed.
- Text at the end without a citation is dropped. The answer is then marked
  `text_removed`, and the page says that it may be incomplete.
- If nothing was cited at all, or the model wrote `NO_ANSWER`, the answer is the fixed
  sentence "I could not find the answer in your documents." and `refused` is true.

**What the filter cannot do:** it checks that a citation is there and names a real
passage. It cannot check that the passage really says what the sentence claims.

### Saving and the cost

The question and the answer are saved in one transaction. If anything fails before, none
of them is saved. The cost of the answer is the sum of the `usage_logs` rows with its
`execution_id`: the embedding of the question and the model call. It is sent in the last
event and shown under the answer.

### The answer cache

Redis remembers, for one hour, which saved answer fits a question
(`ANSWER_CACHE_TTL_SECONDS`).

- The key is a hash of: the user, the question (spaces normalised), the valid index of
  each ready document, both models, the prompt version and the search settings. If a
  document is added, deleted or processed again, the key changes.
- Redis holds only the ID of a message. The text is read from PostgreSQL with the user's
  ID in the query. No text of a document or a chat is ever in Redis.
- Only complete answers of the default model with sources are remembered. Never a
  refusal, an answer that was cut off, an answer that lost text, or an answer of the
  agent.
- A hit is saved as a new message, costs nothing, and writes a `usage_logs` row with the
  operation `chat_cached` so reports can count what the cache saved.
- If Redis does not answer, the question is answered in the normal way.

### The stream

`EventStream` sends Server-Sent Events. The HTTP status is sent with the first event. So
a problem before the first event is a normal error answer (429, 503, ...), and a problem
after it is an event named `error`. If the browser leaves, the work is cancelled, which
also closes the stream of OpenAI.

## 8. The agent

Files: `services/agent/` (`service.py`, `tools.py`, `document_tools.py`, `web_tool.py`,
`report_tool.py`, `budget.py`, `limits.py`), `services/web_search.py`,
`websearch/tavily.py`.

Optional (`AGENT_ENABLED`). A question uses it only if the request says `"agent": true`.
If it is switched off, the answer is an error. The app never quietly answers without it.

### The loop

1. Check that the day has money for a run. List up to 20 documents of the user. The
   model sees them as `D1`, `D2`, ... and never sees a real ID.
2. Ask `gpt-6-luna` with the prompt `agent@2` and the tools. It answers, or it asks for
   one tool.
3. Check the call, run the tool, give the result back. Go to 2.
4. When a limit is near, ask one last time with only the report tool on offer. The
   model must now answer, or hand in its report.
5. Let only cited text of the answer through, as in the normal chat.

Each finished tool is sent to the browser as a `step` event: the tool, whether it
worked, one sentence written by the server, and the numbers of the sources it read.
Never the arguments of the model and never text from a document.

### The tools

| Tool | What it does | Per run |
|---|---|---|
| `search_documents` | The same search as in the chat: up to 5 passages for a query of the model | 3 |
| `summarize_document` | A summary of one document, at most 200 words, from its first 12,000 bytes of text. It says so if it read only a part. Saved in `media_texts` and used again | 2 |
| `web_search` | One search with Tavily, up to 3 results. Only if `WEB_SEARCH_ENABLED` is on **and** the request says `"web_search": true` | 1 |
| `generate_report` | Only if the question asks for a report. Ends the run. The model hands in findings with source numbers, and the server writes the report | 1 |

### The limits of one run

| Limit | Value | Where |
|---|---|---|
| Calls of the chat model, including the answer | 5 | `limits.py` |
| Attempts per call | 2 (other calls: 3) | `limits.py` |
| Size of one call | 16,384 bytes of messages and tool descriptions | `limits.py` |
| Time for one tool | 15 seconds | `limits.py` |
| Time for the whole run | 60 seconds, of which 20 are kept for the answer | `limits.py` |
| Tokens of one answer | 700 | `limits.py` |
| Money for the whole run | `AGENT_MAX_COST_USD`, default $0.01 | `budget.py` |

Each limit is checked **before** the work that could break it. One model call and the
money for it are always kept for the answer, so a run cannot spend everything on tools
and end with nothing.

### How it is kept safe

The model has read documents and web pages that anybody could have written. So a tool
call is treated like input from a stranger (`tools.py`):

- The name must be one of our tools, and the tool must be on offer in this run.
- The arguments must fit exactly. Unknown fields and wrong types are refused.
- The same call is not made twice.
- Every tool gets the user from the login token, never from the model.
- **A web query may only use words from the user's question.** By the time the model
  writes a query it may have read private documents. This rule stops a name or a number
  from a document from reaching the search service.
- Web searches are counted in `usage_logs`: 5 per user per day and 300 per month for the
  whole server by default.

### The report

The model does not write the report. It calls `generate_report` with a list of findings
and a list of points it could not find. The server (`report_tool.py`):

1. keeps a finding only if it cites a source that a tool of this run has shown,
2. turns every text into plain text: no link, no image, no HTML, no formatting,
3. writes the headings, the list of sources and a section about the limits of the report
   itself, from what the run really did.

The result is Markdown. The page offers it as a `.md` file, built in the browser from
the text that is already there. **There is no PDF export.**

## 9. The model layer

Files: `llm/base.py`, `llm/openai_provider.py`, `llm/local_provider.py`,
`llm/openai_embeddings.py`, `llm/openai_transcription.py`, `llm/pricing.py`,
`llm/tracing.py`, `services/llm.py`.

`LLMProvider` is a protocol with two implementations. Services never call a provider.
They call `LLMService`, which wraps every call:

```
reserve the highest possible cost  ->  call the provider  ->  settle the real cost
                                         (trace, log)
```

| | OpenAI provider | Local provider |
|---|---|---|
| Model | `OPENAI_MODEL`: `gpt-6-luna` (default) or `gpt-4o-mini` | A GGUF file in `llama-server` |
| Attempts | 3, with a random, growing wait | No fallback to OpenAI, ever |
| Timeouts | 30 seconds to the first text, 60 seconds for the rest of a stream | `LOCAL_MODEL_TIMEOUT_SECONDS` (120) |
| Price | From the table in `pricing.py` | 0 |
| Tools | Yes | No. The agent refuses it |
| Output | 1000 tokens by default | 256 tokens |

- `gpt-6-luna` is called with reasoning switched off: hidden "thinking" tokens are paid.
- Prices are a table in the code, checked against OpenAI's price page on 2026-12-16.
  They are not read from OpenAI. If OpenAI changes a price, the table must be changed.
- Tracing with Langfuse is off unless both keys are set. By default it sends sizes,
  costs and timings but not the text (`LANGFUSE_CAPTURE_CONTENT=false`).
- The local model is switched off in production by the Compose file itself. In
  development, `LOCAL_MODEL_EXPERIMENTAL` offers it to admins only.

All prompts are in `llm/prompts.py`, each with a name and a version: `answer@1`,
`describe_image@1`, `describe_video@1`, `agent@2`, `summarize_document@1`, `judge@1`
(only for the evals). The label goes into logs, traces, cache keys and `media_texts`.

## 10. Cost controls

Files: `services/cost_guard.py`, `repositories/usage.py`, `llm/pricing.py`,
`services/agent/budget.py`, `services/web_search.py`.

The real cost of a call is known only after it. Two calls at the same moment could both
see "below the limit" and both spend. So every paid call goes through three steps:

1. **Reserve.** One transaction locks, adds up today's rows, and saves a `usage_logs`
   row with the **highest possible** cost of the call: the full input, the largest
   allowed output, and every attempt. `is_estimate` is true. If the sum would pass a
   limit, the call is refused and nothing is bought.
2. **Call.**
3. **Settle** with the real cost that OpenAI reported, or **release** the row if the
   call certainly cost nothing. If an attempt failed in a way that may still be billed,
   its highest cost stays, marked as an estimate.

If step 3 never happens, the reservation stays. The app would rather count too much than
too little.

| Limit | Setting | Default | Error |
|---|---|---|---|
| One user, per day (UTC) | `DAILY_COST_LIMIT_USD` | 0.025 | 429 `daily_limit_reached` |
| All users together, per day (UTC) | `DAILY_COST_LIMIT_TOTAL_USD` | empty: no such limit | 429 `service_limit_reached` |
| One run of the agent | `AGENT_MAX_COST_USD` | 0.01 | The run ends with what it has |
| Web searches, one user per day | `WEB_SEARCHES_PER_USER_PER_DAY` | 5 | The tool is refused |
| Web searches, everybody per month | `WEB_SEARCHES_PER_MONTH` | 300 | The tool is refused |

**The two locks.** The per-user check locks the user's row. The total check takes a
PostgreSQL advisory lock that every paid call of every process waits for: a question in
the API, an upload in the worker, a second tab. They are always taken in the same order,
and the transaction is committed before the model is asked, so a lock is held for
milliseconds.

**What else keeps the bill down:** the answer cache, texts and vectors that are never
bought twice, the check of the whole cost before a large document or video starts, no
embedding at all when a user has no ready document, and reasoning switched off.

**Operations in `usage_logs`:** `chat`, `chat_cached`, `question_embedding`, `embedding`,
`image_description`, `video_description`, `transcription`, `agent`, `agent_summary`,
`web_search`.

**What the numbers are.** Tokens that the API reported, times the list prices in the
code. The bill of OpenAI is not read. The limits protect against the app spending more
than intended. The last safety is outside the app: an OpenAI project with prepaid credit
and no auto-recharge.

## 11. Rate limits

Files: `core/rate_limit.py`, `api/rate_limits.py`.

Not slowapi: it calls Redis without `await` and blocks the event loop. This is an own
limiter with fixed windows. One Lua script increments the counter and sets its end in
one step, so two requests at the same moment can never both read the same count.

| Rule | Limit | Counted per | If Redis is down |
|---|---|---|---|
| `login` | 5 per minute | address | 503 |
| `login_account` | 10 per 15 minutes | account (also for emails that do not exist) | 503 |
| `register` (also a first login with Google) | 3 per hour | address | 503 |
| `google_nonce` | 30 per minute | address | 503 |
| `chat` | 20 per minute | user | 503 |
| `upload` | 10 per hour | user | 503 |
| `document_delete` | 30 per minute | user | 503 |
| `general` (everything that only reads) | 120 per minute | user | the request passes |
| refresh (shares the counter of `general`) | 120 per minute | address | 503 |

- **Fail closed.** A route that costs money, changes something or gives out a login
  answers 503 `rate_limit_unavailable` when Redis does not answer within half a second.
  Reading goes on without a count.
- A fixed window is simple, but not exact: at the border of two windows up to twice the
  limit can pass for a moment.
- The name of a counter is an HMAC of the client, so nobody who can list the keys of
  Redis learns an email or an address.
- **The address** is the one of the connection, never a header that the client can
  write. Behind proxies, each hop believes only the hop directly in front of it:
  Caddy → nginx (`TRUSTED_PROXIES`) → Uvicorn (`FORWARDED_ALLOW_IPS`). See
  [deployment.md](deployment.md#who-the-visitor-is-trusted-proxy).
- Every route names one rule in its decorator, and a test fails if one has none.

## 12. Deleting a document

Files: `services/documents.py`, `services/document_cleanup.py`,
`services/document_lock.py`. The full story is in
[data-lifecycle.md](data-lifecycle.md).

1. **One transaction** deletes the `documents` row (its chunks and media texts follow)
   and writes a `document_deletions` row. From this moment nothing in the app can reach
   the document: not the list, the search, the chat or the agent.
2. A worker takes the **lock of the document**. The worker that processes a document
   holds the same lock, so the clean-up knows that nobody is still writing.
3. It removes the vectors, the file and the thumbnail, and checks that all three are
   gone. The row becomes `confirming`.
4. A minute later it looks again. If nothing is there, the row is `verified`. It is
   looked at again after 5 minutes, an hour, a day, and then weekly, because something
   that was on its way can arrive late.
5. After 10 failed attempts the row is `failed` and the log has
   `document_cleanup_gave_up`. A person must look.

Chats keep their answers and the sources named in them. The history marks sources whose
document is gone, and nothing of that document can be opened.

**A user cannot be deleted.** There is no route and no service for it.

## 13. The frontend

Files: `frontend/src/`. React 18, TypeScript, Vite, Tailwind, shadcn/ui, TanStack Query,
React Router.

| Path | Page |
|---|---|
| `/login`, `/register` | Only for guests. The Google button and the link to registration follow `GET /auth/providers` |
| `/` and `/chats/:chatId` | The chat: streamed answer, source cards, agent steps, cost, report download |
| `/chats` | All conversations |
| `/documents` | Upload with drag and drop, the list with live status, delete with confirmation |
| `/admin` | Only for admins |

- `src/api/client.ts` is the only place that calls `fetch()`. It adds the token, refreshes
  it once when a request answers 401, and turns every problem into one error type with
  the `request_id`.
- `src/api/event-stream.ts` reads the answer stream with `fetch` and a reader, because
  the browser's own `EventSource` cannot send a POST or an `Authorization` header.
- The document list asks the server again while a document is `queued` or `processing`.
- In production nginx serves the built files, and `/api/` goes to the API on the same
  address. So there is no CORS, and the page gets its own strict
  Content-Security-Policy from nginx.

## 14. Deployment

One Linux server, Docker Compose, eight containers: `caddy`, `frontend` (nginx), `api`,
`worker`, `migrate` (runs once), `postgres`, `redis`, `chroma`.

- Only Caddy has open ports (80 and 443). It gets and renews the certificate.
- The data services are on a network that cannot reach the internet and have no ports.
- Every container runs as a normal user, with a read-only file system, no capabilities,
  and limits on memory and processes.
- Secrets are files in `./secrets`, shown to a container as `/run/secrets/<name>`.
- Nothing deploys by itself. CI builds and starts the same stack on every change, and an
  update on the server is `git pull`, a build and a restart by hand.

Details: [deployment.md](deployment.md) for the stack,
[demo-server.md](demo-server.md) for the server at Azure, [runbook.md](runbook.md) for
the daily work.

## 15. Security, in one table

| Risk | What stands against it | Where |
|---|---|---|
| Guessing passwords | Two rate limits, Argon2id, one answer for every failed login | sections 4, 11 |
| Reading another user's data | The owner in every query, vector hits confirmed in PostgreSQL, 404 instead of 403 for things of others | sections 2, 7 |
| A hostile file | Type by first bytes, no parsing in the API, parsing in limited separate processes | sections 5, 6 |
| Text in a document that gives orders to the model | Data in JSON, rules in the system message, only cited text is shown, tool calls are checked, reports are written by code | sections 7, 8 |
| Private text leaving through the web search | A query may only use words of the question, and the user allows the web per question | section 8 |
| Spending more than intended | Reservations, two daily limits, a limit per run | section 10 |
| Flooding | Rate limits that fail closed, body size limits, a limit of 50 documents | sections 2, 11 |
| A changed address to get around limits | Each proxy believes only the one in front of it | section 11 |
| Content shown as a page | Strict CSP for the API and the page, `nosniff`, `X-Frame-Options: DENY`, files of users sent with `no-store` | [deployment.md](deployment.md#the-page-headers) |
| A broken container | No root, read-only, no capabilities, no way out for data services | [deployment.md](deployment.md#what-protects-each-container) |
| Secrets in logs or images | Secrets as files, structured logs without content, a hook that blocks keys in commits | [deployment.md](deployment.md#settings-and-secrets) |

## 16. Limitations

What the code does not do. Each line was checked against the code.

**Answers**

- **Each question stands alone.** `build_messages()` sends the rules, the passages and
  the question. Earlier turns are saved and shown, but not sent. A follow-up such as
  "and the second one?" does not work.
- **Citations are forced, not proven.** The filter removes text without a valid
  citation. It cannot tell whether the cited passage supports the sentence.
- **No lower limit for similarity, no reranking, no keyword search.** The five nearest
  chunks are always sent, also when none of them fits. The model must then answer
  `NO_ANSWER`.
- **An answer is at most 1000 tokens** (700 with the agent, 256 with the local model).
- **The agent can read only a part** of a long document or of many passages. It says so
  when it happens.

**Documents**

- **No OCR.** A scanned PDF without a text layer ends as `failed`.
- **PDF, PNG, JPG and MP4 only**, 20 MB, 500 pages, 3 minutes, 50 documents per user.
- **A video citation is exact to about 30 seconds.**
- **Reports are Markdown.** No PDF export.
- **A document cannot be renamed or replaced**, only deleted and uploaded again.

**Accounts**

- **No account deletion**, no password reset, no confirmation of the email address, no
  second factor.
- **No logout on the server** and no list of revoked tokens. Closing an account
  (`set-active`) is the only way to end its tokens at once.
- **A Google account cannot be linked** to an existing password account.
- **The admin page is read-only.** It cannot change a role or close an account.

**Operations**

- **Prices are a table in the code.** A price change at OpenAI needs a code change.
- **Costs are recorded, not billed.** The app never reads the bill of OpenAI.
- **Fixed-window rate limits** let up to twice the limit pass at a window border.
- **The storage is a local disk.** The interface is ready for an object store, and none
  is built. The API and the worker must share one volume, so they must be on one machine.
- **One worker process with two jobs at a time.** There is no scaling beyond one machine.
- **No monitoring and no alerts.** A failed clean-up or a full disk is found by a person
  who looks.
- **Nothing was load-tested.**
