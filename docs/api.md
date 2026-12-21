# API reference

Every route of the DocuMind API, with what it takes, what it returns and how it can
fail. This page was written from the routes in `backend/src/app/api/v1/`, the schemas
in `backend/src/app/schemas/` and the OpenAPI description that the app generates.

How the parts behind the routes work: [architecture.md](architecture.md).

- [Conventions](#conventions)
- [Errors](#errors)
- [Rate limits](#rate-limits)
- [Health](#health)
- [Accounts and logins](#accounts-and-logins)
- [Documents](#documents)
- [Chat](#chat)
- [The answer stream](#the-answer-stream)
- [Admin](#admin)
- [Limits in one table](#limits-in-one-table)
- [What the API does not have](#what-the-api-does-not-have)

## Conventions

| Topic | Rule |
|---|---|
| Base path | Everything is under `/api/v1` |
| Format | JSON in and out. Two exceptions: the upload is `multipart/form-data`, and the answer to a question is a stream of events |
| Login | `Authorization: Bearer <access token>`. No cookies |
| IDs | UUIDs |
| Times | ISO 8601 with a time zone, in UTC |
| Money | US dollars as a **text** such as `"0.00012345"`, so no digit is lost to rounding |
| Unknown fields | Refused with 422 in every request body. Nobody can send `"role": "admin"` and hope |
| Request ID | Every answer has the header `X-Request-ID`. Send your own (`[A-Za-z0-9_-]`, up to 64 characters) and it is kept. Errors repeat it in the body |
| Caching | Answers carry `Cache-Control: no-store` |
| Body size | 1 MB, except the upload |

**Interactive docs.** With `API_DOCS_ENABLED=true` (the default in development) the app
serves Swagger UI at `/api/v1/docs` and the OpenAPI description at
`/api/v1/openapi.json`. Production switches both off, and the paths answer 404.

The examples use `$API` for the address and `$TOKEN` for an access token:

```bash
API=http://localhost:8000/api/v1
```

## Errors

Every error has the same body:

```json
{
  "code": "document_not_found",
  "message": "Document not found",
  "request_id": "0d6c1c0e5a4b4f6f8f6f0c1d2e3f4a5b"
}
```

- `code` is for programs. It is stable.
- `message` is for people. It never holds internal details.
- `request_id` finds the log lines of the request.

The only exception is `GET /health`, which keeps its own body when it answers 503.

### Codes that any route can return

| Status | Code | When |
|---|---|---|
| 401 | `not_authenticated` | No token, or one that is wrong, expired, of the wrong kind, or of a closed account |
| 403 | `permission_denied` | The account may not do this, for example a normal user on an admin route |
| 404 | `not_found` | No such path |
| 405 | `method_not_allowed` | The path exists, the method does not |
| 413 | `request_too_large` | The body is larger than the limit |
| 422 | `validation_error` | The body, a query value or an ID has the wrong form. The message names the field. It never repeats what was sent |
| 429 | `rate_limited` | Too many requests. See `Retry-After` |
| 500 | `internal_error` | A bug. The message says nothing. The log has it under the `request_id` |
| 503 | `rate_limit_unavailable` | The counter store did not answer, and this route does not run without a count |

Other framework errors use the HTTP phrase in lowercase with underscores as the code.

### All other codes

| Status | Code | Route |
|---|---|---|
| 400 | `upload_interrupted` | Upload: the connection ended before the file was complete |
| 401 | `invalid_credentials` | Login |
| 401 | `google_token_invalid`, `google_nonce_invalid` | Login with Google |
| 403 | `registration_closed` | Register, first login with Google |
| 403 | `google_email_not_verified` | Login with Google |
| 403 | `demo_read_only` | Upload and delete, for a demo account |
| 404 | `document_not_found`, `thumbnail_not_found`, `video_not_found` | Documents |
| 404 | `chat_not_found` | Chat |
| 408 | `upload_timeout` | Upload: not complete after 300 seconds |
| 409 | `email_taken` | Register |
| 409 | `account_exists` | Login with Google: the email belongs to a password account |
| 409 | `document_limit_reached` | Upload |
| 409 | `model_not_available`, `agent_not_available`, `agent_model_not_supported`, `web_search_not_available` | Chat |
| 413 | `file_too_large` | Upload |
| 415 | `unsupported_file_type` | Upload |
| 422 | `invalid_upload`, `empty_file`, `invalid_video` | Upload |
| 422 | `invalid_cursor` | Lists |
| 429 | `daily_limit_reached` | Chat: the user's budget for the day is used up. `Retry-After` counts to 00:00 UTC |
| 429 | `service_limit_reached` | Chat: the budget of the whole server for the day is used up |
| 429 | `agent_budget_too_low` | Chat with the agent: what is left for the day does not pay for a run |
| 502 | `llm_error` | Chat: the model provider refused the request |
| 503 | `llm_unavailable` | Chat: the model provider did not answer |
| 503 | `search_unavailable` | Chat: the vector store did not answer |
| 503 | `agent_limit_reached` | Chat with the agent: the question and the document list do not fit |
| 503 | `storage_unavailable`, `upload_too_slow`, `video_check_timeout` | Upload |
| 503 | `google_unavailable` | Login with Google |
| 504 | `agent_timeout` | Chat with the agent |

Things of another user answer **404, not 403**. The answer must not say that an ID
exists.

## Rate limits

Every route has one rule. The defaults below can be changed with settings
(`RATE_LIMIT_LOGIN_IP=5/60` means 5 times per 60 seconds).

| Rule | Default | Counted per | Routes |
|---|---|---|---|
| login | 5 per minute | address | `POST /auth/login`, `POST /auth/google` |
| login, per account | 10 per 15 minutes | email | `POST /auth/login` |
| register | 3 per hour | address | `POST /auth/register`, and a first login with Google |
| Google nonce | 30 per minute | address | `POST /auth/google/nonce` |
| chat | 20 per minute | user | `POST /chat` |
| upload | 10 per hour | user | `POST /documents` |
| delete | 30 per minute | user | `DELETE /documents/{id}` |
| general | 120 per minute | user, or address without a login | every `GET` route with a rule, and `POST /auth/refresh` |

Over the limit:

```
HTTP/1.1 429 Too Many Requests
Retry-After: 37

{"code": "rate_limited", "message": "Too many requests. Please try again in 37 seconds.", "request_id": "..."}
```

If the counter store (Redis) does not answer, every rule except `general` answers 503
`rate_limit_unavailable`. `POST /auth/refresh` does the same, although it shares the
counter of `general`. Routes that only read go on without a count.

`GET /health` has no rule: the health checks of Docker call it.

## Health

### `GET /health`

No login. Asks PostgreSQL and Redis.

```json
{"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
```

200 if both answer. 503 with the same body, and `"unavailable"` where it applies, if
one does not.

## Accounts and logins

### `POST /auth/register`

Makes an account with the role `user`. No login.

| Field | Rule |
|---|---|
| `full_name` | 1 to 100 characters, at least one letter, no invisible characters |
| `email` | A valid address. Stored in lowercase |
| `password` | 9 to 128 characters |

```bash
curl -X POST $API/auth/register -H 'Content-Type: application/json' \
  -d '{"full_name": "Ada Example", "email": "ada@example.com", "password": "a long password"}'
```

**201**

```json
{
  "id": "8a4c2f0e-1b7d-4c3a-9e5f-2d6b8c0a1e3f",
  "email": "ada@example.com",
  "full_name": "Ada Example",
  "role": "user",
  "created_at": "2026-12-21T09:15:02.118Z"
}
```

Errors: 403 `registration_closed` (`REGISTRATION_ENABLED=false`), 409 `email_taken`,
422, 429, 503. Registering does not log in: call `/auth/login` next.

### `POST /auth/login`

| Field | Rule |
|---|---|
| `email` | A valid address |
| `password` | Up to 128 characters |

**200**

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "bearer",
  "expires_in": 900,
  "refresh_token": "eyJhbGciOiJIUzI1NiIs..."
}
```

`expires_in` is the life of the access token in seconds (15 minutes by default). The
refresh token lives 7 days.

Errors: 401 `invalid_credentials` for **every** failed login (unknown email, wrong
password, closed account, account that only has Google), 422, 429, 503.

### `POST /auth/refresh`

Trades a refresh token for a new access token. No login header.

```json
{"refresh_token": "eyJhbGciOiJIUzI1NiIs..."}
```

**200**

```json
{"access_token": "eyJhbGciOiJIUzI1NiIs...", "token_type": "bearer", "expires_in": 900}
```

There is no new refresh token. After 7 days the user logs in again.
Errors: 401 `not_authenticated`, 422, 429, 503.

### `GET /auth/me`

The account of the token. **200** with the same body as register. Errors: 401, 429.

### `GET /auth/providers`

What the login page may offer. No login.

```json
{"google": {"client_id": "1234567890-abc.apps.googleusercontent.com"}, "registration": true}
```

`google` is `null` if the login with Google is switched off. `registration` is false if
new accounts are closed.

### `POST /auth/google/nonce`

The first step of a login with Google. No login, no body.

```json
{"nonce": "kQ3...43 characters", "secret": "Zr8...43 characters", "expires_in": 600}
```

Give `nonce` to Google's script, and keep `secret` in the memory of the page. The pair
works once. Errors: 404 if Google is switched off, 429, 503.

### `POST /auth/google`

The second step.

| Field | Rule |
|---|---|
| `credential` | The ID token that Google gave to the page. Up to 4096 characters |
| `secret` | The secret of the nonce. Up to 128 characters |

**200** with the same two tokens as `/auth/login`.

| Error | When |
|---|---|
| 401 `google_token_invalid` | The token is not from Google, not for this app, or expired |
| 401 `google_nonce_invalid` | The nonce is unknown, used, expired, or the secret does not fit |
| 403 `google_email_not_verified` | Google has not confirmed the email of that account |
| 403 `registration_closed` | A first login, and new accounts are closed |
| 404 | Google is switched off |
| 409 `account_exists` | The email belongs to an account with a password. Nothing is linked |
| 503 `google_unavailable` | Google's keys could not be loaded |

More: [google-sign-in.md](google-sign-in.md).

## Documents

All routes need a login. A user sees only their own documents.

### The document object

```json
{
  "id": "3f2a9c1e-5b7d-4e8f-a1c3-9d0b2e4f6a8c",
  "filename": "annual-report.pdf",
  "type": "pdf",
  "size_bytes": 482113,
  "status": "ready",
  "error_message": null,
  "created_at": "2026-12-21T09:20:11.402Z",
  "updated_at": "2026-12-21T09:20:19.870Z"
}
```

| Field | Values |
|---|---|
| `type` | `pdf`, `image`, `video` |
| `status` | `queued` → `processing` → `ready` or `failed` |
| `error_message` | Only with `failed`: a sentence for the user |

Only `ready` documents are searched.

### `POST /documents`

Uploads one file. `multipart/form-data` with exactly one part named `file`.

```bash
curl -X POST $API/documents -H "Authorization: Bearer $TOKEN" -F "file=@annual-report.pdf"
```

| Rule | Value |
|---|---|
| Types | PDF, PNG, JPG, MP4. Decided by the first bytes of the file, and the file name must fit |
| Size | `MAX_UPLOAD_MB`, 20 by default |
| Video | At most `MAX_VIDEO_SECONDS`, 180 by default |
| Documents per user | `MAX_DOCUMENTS_PER_USER`, 50 by default |
| Time | The whole upload must arrive within 300 seconds |

**201** with the document, status `queued`. Processing happens afterwards: ask
`GET /documents/{id}` until the status is `ready` or `failed`.

**200** with the existing document if this user has uploaded exactly these bytes before.
Nothing is processed or paid again. If that document had failed, it is queued again.

Errors: 400 `upload_interrupted`, 403 `demo_read_only`, 408 `upload_timeout`, 409
`document_limit_reached`, 413 `file_too_large` or `request_too_large`, 415
`unsupported_file_type`, 422 `invalid_upload` (not one part named `file`), `empty_file`,
`invalid_video`, 429, 503.

### `GET /documents`

The user's documents, newest first.

| Query | Default | Rule |
|---|---|---|
| `limit` | 20 | 1 to 100 |
| `cursor` | none | The `next_cursor` of the page before |

```json
{"items": [{"id": "...", "filename": "annual-report.pdf", "...": "..."}], "next_cursor": "eyJj...", "total": 37}
```

`next_cursor` is `null` on the last page. `total` counts all documents of the user.
Errors: 422 `invalid_cursor`.

### `GET /documents/{document_id}`

One document. Errors: 404 `document_not_found`.

### `DELETE /documents/{document_id}`

**204**, no body. From this moment the document is gone from every list, search and
answer. Its file and vectors are removed by a worker shortly after. Old answers keep
their text and name the document as deleted.

Errors: 403 `demo_read_only`, 404 `document_not_found`, 429, 503.

### `GET /documents/{document_id}/thumbnail`

The small picture of an image document. **200** `image/jpeg`. Errors: 404
`thumbnail_not_found` (not an image, or not processed yet).

### `GET /documents/{document_id}/video`

The file of a video document. **200** `video/mp4`. Errors: 404 `video_not_found`.

Both file routes need the `Authorization` header, so a plain `<img src>` or
`<video src>` does not work. The page fetches the file and shows it from memory.

## Chat

All routes need a login.

### `POST /chat`

Asks a question. The answer is a stream: see [The answer stream](#the-answer-stream).

| Field | Default | Rule |
|---|---|---|
| `question` | required | 1 to 2000 characters |
| `session_id` | `null` | A conversation of this user to go on with. Without it a new one is made, named after the question |
| `model` | `"default"` | `"default"` or `"local"`. See `GET /chat/models` |
| `agent` | `false` | `true` lets the agent answer. Must be a real boolean, not `"true"` or `1` |
| `web_search` | `false` | `true` allows the agent one web search for this question. Only together with `agent` |

```bash
curl -N -X POST $API/chat -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"question": "What was the revenue in 2025?"}'
```

**Each question is answered alone.** `session_id` only decides where the question and
the answer are saved. Earlier turns are not sent to the model.

Errors **before** the stream starts are normal error answers:

| Error | When |
|---|---|
| 404 `chat_not_found` | `session_id` is not a conversation of this user |
| 409 `model_not_available` | `"local"` is not offered to this account |
| 409 `agent_not_available` | The agent is switched off on this server |
| 409 `agent_model_not_supported` | The agent with `"local"` |
| 409 `web_search_not_available` | The web search is switched off on this server |
| 422 `validation_error` | For example `web_search` without `agent` |
| 429 `rate_limited`, `daily_limit_reached`, `service_limit_reached`, `agent_budget_too_low` | A limit |
| 502 `llm_error`, 503 `llm_unavailable`, `search_unavailable`, `agent_limit_reached` | Something behind the API |

### `GET /chat/models`

The models that this account may choose.

```json
{"items": [{"id": "default", "name": "gpt-6-luna", "local": false, "experimental": false}]}
```

A local model appears here only if the server offers one to this account.

### `GET /chat/agent`

Whether the agent can be used.

```json
{"available": true, "web_search": true, "model": "gpt-6-luna"}
```

### `GET /chat/sessions`

The user's conversations, the one used last first. `limit` 1 to 50 (default 20), and
`cursor`.

```json
{
  "items": [
    {
      "id": "b1d4e7a0-3c6f-4a2b-8d5e-7f9a1c3e5b7d",
      "title": "What was the revenue in 2025?",
      "created_at": "2026-12-21T09:31:40.220Z",
      "updated_at": "2026-12-21T09:31:44.915Z"
    }
  ],
  "next_cursor": null
}
```

A login to a shared demo account sees only the conversations of that login.

### `GET /chat/sessions/{session_id}`

One conversation with its messages. `limit` 1 to 100 (default 50). The page holds the
**newest** messages, in the order they were written. `next_cursor` leads to older ones.

```json
{
  "id": "b1d4e7a0-3c6f-4a2b-8d5e-7f9a1c3e5b7d",
  "title": "What was the revenue in 2025?",
  "created_at": "2026-12-21T09:31:40.220Z",
  "updated_at": "2026-12-21T09:31:44.915Z",
  "messages": [
    {
      "id": "…",
      "role": "user",
      "content": "What was the revenue in 2025?",
      "sources": [],
      "refused": false,
      "model": null,
      "steps": null,
      "report": false,
      "text_removed": false,
      "deleted_documents": [],
      "created_at": "2026-12-21T09:31:40.220Z"
    },
    {
      "id": "…",
      "role": "assistant",
      "content": "The revenue in 2025 was 4.2 million euros [1].",
      "sources": [
        {
          "kind": "passage",
          "number": 1,
          "document_id": "3f2a9c1e-5b7d-4e8f-a1c3-9d0b2e4f6a8c",
          "chunk_id": "…",
          "filename": "annual-report.pdf",
          "type": "pdf",
          "page": 12,
          "start_seconds": null,
          "end_seconds": null
        }
      ],
      "refused": false,
      "model": "gpt-6-luna",
      "steps": null,
      "report": false,
      "text_removed": false,
      "deleted_documents": [],
      "created_at": "2026-12-21T09:31:40.220Z"
    }
  ],
  "next_cursor": null
}
```

| Field | Meaning |
|---|---|
| `sources` | As they were when the answer was written. Only sources that the answer cites |
| `refused` | The answer is the fixed sentence "I could not find the answer in your documents." |
| `steps` | `null` for a normal answer. A list for an answer of the agent, also an empty one |
| `report` | The content is a report in Markdown |
| `text_removed` | Text without a citation was removed, so the answer may be incomplete |
| `deleted_documents` | The IDs of documents among the sources that no longer exist |

Errors: 404 `chat_not_found`.

## The answer stream

`POST /chat` answers **200** with `Content-Type: text/event-stream`. Each event has a
name and one JSON object:

```
event: text
data: {"text": "The revenue in 2025 was 4.2 million euros [1]."}

event: done
data: {"session_id": "b1d4...", "message_id": "9c0e...", "refused": false, "sources": [...], "cost_usd": "0.00011250", "cost_is_estimate": false, "model": "gpt-6-luna", "text_removed": false, "cached": false}
```

| Event | Data | When |
|---|---|---|
| `text` | `{"text": "..."}` | A piece of the answer. Join the pieces in order |
| `step` | `{"number", "tool", "ok", "note", "sources"}` | Only with the agent: one tool has finished |
| `done` | See below | Once, at the end. The answer is saved |
| `error` | `{"code", "message", "request_id"}` | Once, in place of `done`. Nothing was saved |

A stream ends with exactly one `done` or one `error`. A client that sees neither has
lost the connection, and should say so instead of showing half an answer as complete.

Text arrives only after a valid citation follows it, so it comes in sentences, not in
single words.

### `done` of a normal answer

| Field | Type | Meaning |
|---|---|---|
| `session_id` | UUID | The conversation. New if none was sent |
| `message_id` | UUID | The saved answer |
| `refused` | boolean | No passage held the answer |
| `sources` | list | The passages that the answer cites, with `kind: "passage"` |
| `cost_usd` | text or `null` | What this answer cost. `null` if it could not be read |
| `cost_is_estimate` | boolean | Part of the cost is a reservation and not a reported number |
| `model` | text | The model that answered |
| `text_removed` | boolean | Text without a citation was removed |
| `cached` | boolean | A saved answer was sent again. `cost_usd` is then `"0"` and the text came as one `text` event |

### `done` of the agent

The same fields without `cached`, plus `report` (boolean). `sources` can hold three
kinds:

```json
{"kind": "passage", "number": 1, "document_id": "…", "chunk_id": "…", "filename": "annual-report.pdf", "type": "pdf", "page": 12, "start_seconds": null, "end_seconds": null}
{"kind": "summary", "number": 2, "document_id": "…", "filename": "contract.pdf", "type": "pdf"}
{"kind": "web", "number": 3, "url": "https://example.com/article", "title": "An article"}
```

For a video passage, `page` is `null` and `start_seconds` and `end_seconds` are set.

### An agent run

```
event: step
data: {"number": 1, "tool": "search_documents", "ok": true, "note": "Found 5 passages in your documents.", "sources": [1, 2, 3, 4, 5]}

event: step
data: {"number": 2, "tool": "summarize_document", "ok": true, "note": "...", "sources": [6]}

event: text
data: {"text": "The contract runs until 2028 [2]. ..."}

event: done
data: {"session_id": "...", "message_id": "...", "refused": false, "sources": [...], "cost_usd": "0.00094300", "cost_is_estimate": false, "model": "gpt-6-luna", "report": false, "text_removed": false}
```

- `tool` is one of `search_documents`, `summarize_document`, `web_search`,
  `generate_report`, or `unknown` if the model asked for a tool that does not exist.
- `note` is a sentence that the server wrote. It never holds text of a document or the
  arguments of the model.
- `sources` are the numbers of the sources that the step read. Not all of them are
  cited in the end.
- The answer of the agent arrives as **one** `text` event after the last step.

### Reading the stream in a browser

`EventSource` cannot send a POST or an `Authorization` header. Use `fetch()` and read
`response.body` with a reader, as `frontend/src/api/event-stream.ts` does. Check the
status first: an error before the stream is JSON, not events.

## Admin

All routes need a login with the role `admin`. Everybody else gets 403
`permission_denied`. All routes only read. No answer holds a password, a token, a file
name, the text of a document or the text of a chat.

### `GET /admin/summary`

```json
{
  "users": 4,
  "documents": 37,
  "storage_bytes": 48211300,
  "by_status": [{"status": "ready", "documents": 35, "size_bytes": 47000000}],
  "by_type": [{"type": "pdf", "documents": 30, "size_bytes": 21000000}],
  "costs": {
    "recorded_usd": "0.01234500",
    "estimated_usd": "0.00010000",
    "model_calls": 412,
    "estimated_calls": 2,
    "cache_hits": 31
  }
}
```

The numbers above are made up to show the form.

| Field of `costs` | Meaning |
|---|---|
| `recorded_usd` | Known exactly: the provider said what each of these calls used |
| `estimated_usd` | An upper limit, for calls that still run or never said what they used. Not part of `recorded_usd`: add both for the most that may have been spent |
| `model_calls` | Calls of a model, paid or free. Without answers from the cache |
| `estimated_calls` | Those of them whose cost is an estimate |
| `cache_hits` | Answers that came from the cache. Each cost nothing |

### `GET /admin/costs/daily`

`days` 1 to 90 (default 30). One entry per day in UTC, with the fields of `costs` and
`day` (`"2026-12-21"`).

### `GET /admin/users`

`limit` 1 to 100 (default 20), `cursor`. Each item: `id`, `email`, `full_name`, `role`,
`is_active`, `created_at`, `documents`, `storage_bytes`, `recorded_usd`,
`estimated_usd`. Also `next_cursor` and `total`.

### `GET /admin/documents`

`limit` 1 to 100 (default 20), `cursor`. Each item: `id`, `owner_id`, `owner_email`,
`type`, `size_bytes`, `status`, `created_at`. **No file name**: a name can say what a
document is about.

### `GET /admin/cleanups`

What is left to remove after deleted documents. `limit` 1 to 100 (default 50).

```json
{
  "counts": {"pending": 0, "confirming": 1, "verified": 12, "failed": 0},
  "items": [
    {
      "document_id": "…",
      "owner_id": "…",
      "status": "confirming",
      "attempts": 1,
      "last_error": null,
      "created_at": "2026-12-21T10:02:11.000Z",
      "updated_at": "2026-12-21T10:02:14.000Z",
      "next_attempt_at": "2026-12-21T10:03:14.000Z"
    }
  ]
}
```

`last_error` is a short code such as `vectors_unavailable`, never a path or a message
of a library. What to do with a `failed` entry: [runbook.md](runbook.md#a-clean-up-failed).

## Limits in one table

| What | Default | Setting |
|---|---|---|
| Question | 2000 characters | fixed |
| Answer | 1000 tokens, 700 with the agent | fixed |
| Upload | 20 MB | `MAX_UPLOAD_MB` |
| PDF | 500 pages | `MAX_PDF_PAGES` |
| Video | 180 seconds | `MAX_VIDEO_SECONDS` |
| Documents per user | 50 | `MAX_DOCUMENTS_PER_USER` |
| Spending per user and day | $0.025 | `DAILY_COST_LIMIT_USD` |
| Spending of the server per day | no limit | `DAILY_COST_LIMIT_TOTAL_USD` |
| Spending of one agent run | $0.01 | `AGENT_MAX_COST_USD` |
| Time of one agent run | 60 seconds | fixed |
| Web searches per user and day | 5 | `WEB_SEARCHES_PER_USER_PER_DAY` |
| Access token | 15 minutes | `ACCESS_TOKEN_MINUTES` |
| Refresh token | 7 days | `REFRESH_TOKEN_DAYS` |

A day starts at 00:00 UTC.

## What the API does not have

- No route to delete an account, change a password, reset a password or confirm an
  email. The owner of the server changes passwords with `python -m app.manage`.
- No logout route. A client forgets its tokens.
- No route to rename a document, to replace its file or to download a PDF or an image
  in full size. Only the thumbnail and the video file can be fetched.
- No route to delete or rename a conversation.
- No route that changes anything for an admin.
- No webhooks and no API keys for programs. A program logs in like a person.
- No version other than `v1`.
