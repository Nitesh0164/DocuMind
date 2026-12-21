# Runbook

What to do on the server: start, update, look, repair. Each part is short and says which
command to run and what to expect.

Why the parts are built this way: [architecture.md](architecture.md). The routes and
error codes: [api.md](api.md). The stack in detail: [deployment.md](deployment.md). The
server at Azure, step by step: [demo-server.md](demo-server.md).

- [Before anything else](#before-anything-else)
- [The commands](#the-commands)
- [A look at the server](#a-look-at-the-server)
- [Deploy and update](#deploy-and-update)
- [Accounts](#accounts)
- [Keys and secrets](#keys-and-secrets)
- [Backup and restore](#backup-and-restore)
- [Money](#money)
- [Reading the logs](#reading-the-logs)
- [Looking into the database](#looking-into-the-database)
- [When something is wrong](#when-something-is-wrong)
- [What nobody has tried on the server](#what-nobody-has-tried-on-the-server)

## Before anything else

Four rules that prevent the worst mistakes.

1. **Never run `docker compose down --volumes`.** The volumes are the data: the
   database, the vectors, the files, and the certificate. `make demo-down` keeps them.
2. **Never type a secret into a command.** Commands stay in the history of the shell.
   Open the file in an editor and paste it there.
3. **Never delete a row of `document_deletions` by hand.** It is the only thing that
   still knows where the file of a deleted document was.
4. **Make a backup before an update** and before any change to a table by hand.

## The commands

All run in the folder of the repository on the server. The `demo-*` targets are the
production stack plus Caddy, with the settings of `.env.demo`. A server without Caddy
uses the `prod-*` targets and `.env.prod` in the same way.

| Command | What it does |
|---|---|
| `make demo-ps` | The containers and their health |
| `make demo-logs` | Follows the logs of all containers, from the last 100 lines |
| `make demo-build` | Builds the images |
| `make demo-up` | Starts or replaces the containers. Runs new migrations first. Waits until all are healthy |
| `make demo-down` | Stops the containers. Keeps the data |
| `make demo-smoke` | A short check of the whole chain. `url=https://NAME.duckdns.org` checks from outside |
| `make demo-backup` | Database, vectors and files into `backups/`. The app is down for that time |
| `make demo-account email=... name="..." role=user\|admin\|demo` | Makes an account. Asks for the password |
| `make demo-password email=...` | Sets a new password. Asks for it |
| `make demo-seed email=...` | Gives the sample PDFs to an account. Costs a little for embeddings |

For everything else there is the long form. Save it once per shell:

```bash
dc() { docker compose --env-file .env.demo -f docker-compose.prod.yml -f docker-compose.demo.yml "$@"; }
```

The examples below use `dc`.

## A look at the server

Two minutes, in this order.

```bash
make demo-ps
```

Seven containers must be `Up` and `healthy`: `caddy`, `frontend`, `api`, `worker`,
`postgres`, `redis`, `chroma`. The eighth, `migrate`, has run once and is gone. That is
right.

```bash
curl -s https://NAME.duckdns.org/api/v1/health
```

```json
{"status": "ok", "checks": {"database": "ok", "redis": "ok"}}
```

```bash
df -h /            # the disk. Images, logs and uploads all live here
free -m            # memory and swap
dc logs --since 24h api worker | grep -c '"level": "error"'
```

Then the admin page in the browser (an account with the role `admin`): the costs of
the day, and the row "clean-ups". `failed` must be 0.

What the health route does **not** check: ChromaDB, OpenAI, the worker and the disk. An
`ok` means the API reaches PostgreSQL and Redis. Nothing more.

## Deploy and update

The first start of a new server is in
[demo-server.md](demo-server.md#step-1-the-machine), steps 1 to 7.

An update:

```bash
git pull
make demo-backup
make demo-build
make demo-up
make demo-ps
make demo-smoke
```

- `demo-up` starts `migrate` first. If a migration fails, the API and the worker are not
  replaced, and the log of `migrate` says why: `dc logs migrate`.
- On an open server (`REGISTRATION_ENABLED=true`), `make demo-smoke` stops at its line
  about registration. It was written for the closed demo. The lines before it are valid.
- Nothing deploys by itself. A merge to `main` changes nothing on the server.

**Going back.** There is no command for it. Check out the commit before
(`git checkout <commit>`), build and start again. This works only if the update had no
migration. If it had one, the database is ahead of the code: restore the backup from
before the update.

**Changing a setting.** Edit `.env.demo`, then `make demo-up`. Compose replaces the
containers whose settings changed. A wrong value stops the app at its start with a
message that names the setting, and the old containers are gone by then. So check the
value twice. `.env.prod.example` and `.env.demo.example` list the settings.

## Accounts

The stack must be running.

```bash
make demo-account email=someone@example.com name="Some One" role=user
make demo-password email=someone@example.com
```

Close an account, or open it again. A closed account is refused at once, also with the
tokens it already has:

```bash
dc exec api python -m app.manage set-active --email someone@example.com --active no
dc exec api python -m app.manage set-active --email someone@example.com --active yes
```

| Task | How |
|---|---|
| Make an admin | Only `make demo-account ... role=admin`. No route can do it |
| A user forgot the password | `make demo-password`. There is no reset by email |
| Lock somebody out now | `set-active --active no` |
| Log everybody out | Change `jwt_secret`. See below |
| Close registration | `REGISTRATION_ENABLED=false` in `.env.demo`, then `make demo-up`. A first login with Google is closed with it |
| Delete an account | **Not possible.** There is no command and no route. Close it instead |

A new password does not end the tokens from before. They end by themselves: the
access token after 15 minutes, the refresh token after 7 days. While an account is
closed they are refused, and they work again when it is opened. The only way to end
them for good is a new `jwt_secret`, which logs everybody out.

## Keys and secrets

Each secret is one file in `secrets/`. [Settings and secrets](deployment.md#settings-and-secrets)
explains who reads which file.

| Secret | Steps | Effect |
|---|---|---|
| OpenAI key | Make a new key in the OpenAI project. `nano secrets/openai_api_key`, replace the line. Replace the containers (below). Delete the old key at OpenAI | None for users |
| Tavily key | `nano secrets/tavily_api_key`. Replace the containers | None for users |
| Langfuse keys | Both files, `langfuse_public_key` and `langfuse_secret_key`. Replace the containers | None for users |
| `jwt_secret` | Replace the line with a new long random value (below). Replace the containers | **Everybody is logged out.** The names of the rate-limit counters change too, so all counts start again |
| Redis password | The same value into `redis_password` **and** into `redis_url`. Replace the containers, Redis too | A short stop |
| PostgreSQL password | First `ALTER USER documind PASSWORD '...'` in the database. Then the same value into `postgres_password` **and** into `database_url`. Replace the containers | A short stop. The file alone changes nothing: PostgreSQL reads it only when its volume is empty |
| Google client ID | Not a secret. `GOOGLE_CLIENT_ID` in `.env.demo`, then `make demo-up`. The address of the server must be an "Authorized JavaScript origin" of that client | People with a Google account keep their account |

A new random value, without showing it on the screen. The files that
`make_secrets.py` wrote are read-only, so they are opened for writing first:

```bash
chmod 644 secrets/jwt_secret
python3 -c "import secrets; print(secrets.token_hex(32))" > secrets/jwt_secret
chmod 444 secrets/jwt_secret
```

**A running container keeps the value it read at its start.** Compose compares the
settings of a container, not the content of a secret file. So after a changed file,
`make demo-up` may say that everything is up to date and change nothing. Replace the
containers that read the secret yourself:

```bash
dc up --detach --wait --no-build --force-recreate api worker          # keys, jwt_secret, the PostgreSQL password
dc up --detach --wait --no-build --force-recreate redis api worker    # the Redis password
```

**If a key has leaked:** delete it at the provider first. That stops the damage. Then
do the steps above. Then look at the usage page of the provider for calls that were not
yours.

## Backup and restore

```bash
make demo-backup                                  # writes backups/documind-<UTC time>/
```

There is no `demo-restore` target. Use the production one with the settings of the demo:

```bash
make PROD_ENV_FILE=.env.demo PROD_EXTRA_FILE=docker-compose.demo.yml \
  prod-restore from=backups/documind-<UTC time>
```

- A backup holds the database, the vectors and the files **from the same moment**. One
  without the others is worth little.
- The app is down while a backup runs.
- A restore replaces **everything** that is there now. It checks the checksums of the
  backup first and swaps the database only when the new one is complete. Afterwards it
  empties Redis, and the app queues waiting work again from the database.
- Redis is not in a backup. Nothing in it is needed.
- A backup holds everything the app holds. Keep it as safe as the secrets.
- Backups stay on the same disk. Copy them to another machine if the data matters. A
  timer that runs the backup every night is described in
  [demo-server.md](demo-server.md#backups).

Details of both scripts: [Data, backup and restore](deployment.md#data-backup-and-restore).

## Money

### Stop all spending now

From the fastest to the most complete:

1. **At OpenAI:** delete the key of the server's project. Every paid call fails from
   that second. Uploads end as `failed`, and questions answer 502 `llm_error`.
2. **On the server:** `dc stop api worker`. The page still loads, and every request
   fails.
3. **Everything:** `make demo-down`. The data stays.

The machine itself costs credit while it exists. To stop that, stop (deallocate) it in
the Azure portal.

### Change the limits

In `.env.demo`, then `make demo-up`:

| Setting | Meaning |
|---|---|
| `DAILY_COST_LIMIT_USD` | One account per day |
| `DAILY_COST_LIMIT_TOTAL_USD` | All accounts together per day. **Empty means no limit** |
| `AGENT_MAX_COST_USD` | One run of the agent. Must not be more than the limit per account |
| `AGENT_ENABLED`, `WEB_SEARCH_ENABLED` | `false` switches the feature off |
| `WEB_SEARCHES_PER_USER_PER_DAY`, `WEB_SEARCHES_PER_MONTH` | The counts of the web search |

A day starts at 00:00 UTC. A limit that was reached opens again then, by itself.

### What was spent

The admin page shows it per day and per user. The same from the database:

```sql
-- Today, by kind of work
SELECT operation, count(*) AS calls, sum(cost_usd) AS usd,
       count(*) FILTER (WHERE is_estimate) AS estimates
FROM usage_logs
WHERE created_at >= date_trunc('day', now(), 'UTC')
GROUP BY operation ORDER BY usd DESC;

-- Today, by user
SELECT user_id, sum(cost_usd) AS usd
FROM usage_logs
WHERE created_at >= date_trunc('day', now(), 'UTC')
GROUP BY user_id ORDER BY usd DESC LIMIT 10;
```

These numbers are tokens times the prices in `backend/src/app/llm/pricing.py`. They are
not the bill. Compare them with the usage page of OpenAI from time to time. A row with
`is_estimate = true` is a reservation that was never settled: the real cost is at most
that.

## Reading the logs

Every line of the API and the worker is one JSON object:

```json
{"event": "request_finished", "method": "POST", "path": "/api/v1/chat", "status": 200, "duration_ms": 2315.4, "request_id": "0d6c1c0e...", "level": "info", "logger": "app.core.middleware", "timestamp": "2026-12-21T09:31:44.915Z"}
```

Docker keeps 5 files of 10 MB per container. Older lines are gone.

```bash
dc logs --since 1h api                       # one container
dc logs --since 1h api worker | grep '"level": "error"'
dc logs api worker | grep 0d6c1c0e           # everything of one request
dc logs worker | grep 3f2a9c1e               # everything about one document
```

**From an error to its cause.** Every error answer has a `request_id` in its body, and
every answer has it in the header `X-Request-ID`. The page does not show it: open the
network tab of the browser. Search for it in the logs of `api` and `worker`: the job
that an upload or a delete starts carries the same ID.

### Events worth knowing

| Event | Level | Meaning |
|---|---|---|
| `request_finished` | info | One line per request: method, path, status, duration |
| `unhandled_error` | error | A bug. The line has the traceback |
| `health_check_failed` | warning | PostgreSQL or Redis did not answer the health route |
| `login_failed`, `google_login_failed` | warning | A failed login. Many of them from one place: somebody is guessing |
| `rate_limited` | info | A request over a limit, with the name of the rule |
| `registration_refused` | warning | Somebody tried to register while it is closed |
| `ingestion_started`, `ingestion_finished` | info | A document, from the claim to `ready` |
| `ingestion_failed` | warning or error | A document ended as `failed`, with the reason |
| `ingestion_attempt_failed` | error | An attempt crashed. It is tried again, up to 3 times |
| `claim_lost` | warning | A worker was too slow and another took over. Harmless if rare |
| `pdf_program_failed`, `image_program_failed`, `video_program_failed` | warning | The program that opens a file crashed or hit a limit |
| `llm_call_retried` | warning | OpenAI did not answer and was asked again |
| `llm_call_failed`, `llm_stream_failed` | error | OpenAI did not answer after all attempts, or refused |
| `vector_store_failed` | warning | ChromaDB did not answer |
| `uncited_text_dropped` | warning | The model wrote text without a citation, and it was removed |
| `question_answered` | info | One line per answer: model, number of sources, cost, whether refused |
| `usage_not_settled`, `usage_not_released` | error | A reservation stayed. The cost of the day is counted too high, never too low |
| `cost_not_read` | error | An answer was sent without its cost |
| `answer_cache_unavailable` | warning | Redis did not answer the cache. The question was answered normally |
| `web_search_limit_reached`, `web_search_failed` | warning | The web search of the agent |
| `agent_step_timed_out`, `agent_call_limit_reached` | warning | A run of the agent hit a limit and answered with what it had |
| `document_cleanup_verified` | info | Everything of a deleted document is gone |
| `document_cleanup_found_again` | warning | Something of a deleted document came back and is removed again |
| `document_cleanup_gave_up` | error | **A person must look.** See [below](#a-clean-up-failed) |
| `admin_read` | info | An admin opened an admin route |

Logs never hold a password, a token, a question, an answer or text of a document.

The lines of `frontend` (nginx) and `caddy` are access logs in their own formats.

## Looking into the database

```bash
dc exec postgres psql -U documind -d documind
```

Read first. Change only what this page names.

```sql
-- Documents that are not ready
SELECT id, owner_id, type, status, attempts, error_message, updated_at
FROM documents WHERE status <> 'ready' ORDER BY updated_at DESC LIMIT 20;

-- Clean-ups after deleted documents
SELECT status, count(*) FROM document_deletions GROUP BY status;

-- Which migration the database has
SELECT version_num FROM alembic_version;
```

## When something is wrong

### The page does not open

| Check | If it fails |
|---|---|
| `make demo-ps`: is `caddy` up? | `dc logs caddy`. Then `make demo-up` |
| `curl -sI http://NAME.duckdns.org/` answers 308? | No answer: the firewall of the machine or of Azure does not let 80 and 443 in, or the name points to another address |
| `nslookup NAME.duckdns.org` shows the address of the machine? | Set it again at DuckDNS. The address changes if the machine was deallocated without a fixed address |
| The browser warns about the certificate? | `dc logs caddy \| grep -i -e error -e obtain`. Caddy needs ports 80 and 443 open and the right name. Do not delete the volume `caddy_data`: Let's Encrypt gives only 5 certificates per week for one name |
| The page opens but is white? | The browser console. A blocked script means the Content-Security-Policy of nginx does not fit. `dc logs frontend` |

### The page opens, but every request fails

```bash
curl -s https://NAME.duckdns.org/api/v1/health
```

| Answer | Meaning | Do |
|---|---|---|
| 502 or 504 from nginx | The API is not running | `make demo-ps`, `dc logs --tail 50 api` |
| `"database": "unavailable"` | PostgreSQL | `dc logs --tail 50 postgres`. Is the disk full (`df -h /`)? Then `dc restart postgres` |
| `"redis": "unavailable"` | Redis | `dc logs --tail 50 redis`, then `dc restart redis` |

The API starts also when a store is down, so that this route can say which one.

### The API does not start

`dc logs api` shows the reason in its last lines. The usual ones:

- A setting is wrong or missing. The message names it and never repeats a secret. For
  example: the OpenAI key is still the placeholder, `jwt_secret` is shorter than 32
  characters, or `AGENT_MAX_COST_USD` is above `DAILY_COST_LIMIT_USD`.
- `migrate` failed. Then the API and the worker are not started at all: `dc logs migrate`.
- A secret file cannot be read. A container runs as a user of its own, so a file must
  be readable for everybody (`0444` or `0644`) in a folder that only you can enter
  (`0700`).

### Logins answer 503

`rate_limit_unavailable`: Redis does not answer. Logins, questions, uploads and deletes
are refused on purpose while nothing can count them. Lists and pages still load. Repair
Redis as above. Nothing is lost: the counters start again, the worker's timers queue
waiting documents and clean-ups again, and saved answers are still in PostgreSQL.

### Somebody gets 429

| Code | Meaning | Do |
|---|---|---|
| `rate_limited` | Too many requests. `Retry-After` says how long to wait | Wait. Or change the rule (`RATE_LIMIT_...` in `.env.demo`) |
| `daily_limit_reached` | The account has used its budget of the day | Wait for 00:00 UTC, or raise `DAILY_COST_LIMIT_USD` |
| `service_limit_reached` | The whole server has used its budget of the day. **Nobody** can ask, also not the owner | Wait for 00:00 UTC, or raise `DAILY_COST_LIMIT_TOTAL_USD` |
| `agent_budget_too_low` | What is left does not pay for a run of the agent | A normal question may still work |

If everybody behind one address is limited together (an office, a university), that is
the rules per address doing their work: `login` and `register`. If **all** visitors
seem to share one address, nginx does not see the real one. Check `TRUSTED_PROXIES`:
[Who the visitor is](deployment.md#who-the-visitor-is-trusted-proxy).

### A document stays `queued` or `processing`

```bash
make demo-ps                         # is the worker healthy?
dc logs --since 15m worker | grep <the first 8 characters of the document ID>
```

| What the log shows | Meaning | Do |
|---|---|---|
| Nothing at all | The job never reached the worker | Wait a minute: a timer queues waiting documents again. If nothing comes, `dc restart worker` |
| `ingestion_skipped` with `document_busy` | Another attempt holds the document | Wait. A claim ends after 6 minutes |
| `llm_call_retried`, then back to `queued` | OpenAI is slow or down | It is tried 3 times, after 30 seconds and 2 minutes |
| `ingestion_attempt_failed` | A crash | Read the traceback. After 3 attempts the document is `failed` |
| The worker restarts again and again | Memory. A large PDF or video hit the limit of the container | `dc logs worker`, `free -m`. The document will end as `failed` after 3 attempts |

### A document is `failed`

The user sees the reason in the list. The same text is in `documents.error_message`.

| Message starts with | Cause | Do |
|---|---|---|
| "Your daily limit does not cover this document" | The budget of the day | Upload it again after 00:00 UTC. What was already bought is not paid again |
| "The document is too large for your daily limit" | It would cost more than a whole day | Split it, or raise the limit |
| "The document could not be processed" | OpenAI or ChromaDB failed 3 times, or the key is wrong | Check the key and the logs. Then upload the same file again: that starts a new attempt |
| "The stored file is missing" | The file is gone from the storage | Upload it again. If this happens more than once, look at the volume `uploads_data` |
| Anything about the file itself (no text, damaged, too many pages) | The file | A scanned PDF has no text layer, and there is no OCR. Nothing to repair on the server |

Uploading the same file again is the only way to start a failed document again. There
is no button and no command for it.

### Questions fail

| What the user sees | Code | Do |
|---|---|---|
| "I could not find the answer in your documents." | none, `refused: true` | Not an error. No passage held the answer, or the model cited nothing. Is the document `ready`? |
| An error after a few seconds | 503 `llm_unavailable` | OpenAI did not answer. Look at `llm_call_failed` in the log, and at the status page of OpenAI |
| An error at once | 502 `llm_error` | OpenAI refused. Usually the key: wrong, deleted, or out of credit |
| An error at once | 503 `search_unavailable` | ChromaDB. `make demo-ps`, `dc logs --tail 50 chroma`, `dc restart chroma` |
| The answer stops in the middle | event `error` | The stream broke. Nothing was saved. Ask again |
| The agent: 504 `agent_timeout` | | A run took longer than 60 seconds and had found nothing. Ask a narrower question |
| The agent: 409 `agent_not_available` | | `AGENT_ENABLED` is false |

An answer that is wrong, but has citations: the app cannot notice that. Open the cited
passage and compare. See [Limitations](architecture.md#16-limitations).

### A clean-up failed

The admin page shows `failed` above 0, or the log has `document_cleanup_gave_up`.

```sql
SELECT document_id, owner_id, attempts, last_error, updated_at
FROM document_deletions WHERE status = 'failed';
```

| `last_error` | Cause |
|---|---|
| `vectors_unavailable` | ChromaDB did not answer |
| `storage_unavailable` | The file storage could not be read or written |
| `document_busy` | A worker held the lock of the document all the time |
| `not_empty`, `found_again` | Something was still there, or came back |
| `document_exists` | The document has a row again. Nothing may be removed |
| `too_slow`, `unexpected`, `worker_crashed` | The attempt itself |

Repair the cause. Then give the rows their attempts back. The worker starts within a
minute:

```sql
UPDATE document_deletions
SET status = 'pending', attempts = 0, last_error = NULL, next_attempt_at = now()
WHERE status = 'failed';
```

The whole story: [data-lifecycle.md](data-lifecycle.md#if-a-clean-up-has-failed).

### The disk is full

```bash
df -h /
docker system df
```

| What is large | Do |
|---|---|
| Build cache and old images | `docker builder prune` and `docker image prune`. Both ask first. **Not** `docker system prune --volumes` |
| `backups/` | Delete old folders, after copying what you want to keep |
| Uploads | The admin page shows the storage per user. Only users can delete their documents |
| Logs | Limited to 50 MB per container by the Compose file |

PostgreSQL stops accepting writes when the disk is full. Free space first, then
`dc restart postgres`.

### Memory is short

`free -m`, and `docker stats --no-stream`. Each container has a limit in
`docker-compose.prod.yml`. A container that passes its limit is stopped by Docker and
started again. The worker is the usual one: a large PDF or a video. Its jobs are tried
again, and a document that keeps failing ends as `failed` after 3 attempts.

### After a restart of the machine

Every container has `restart: unless-stopped`, so Docker starts them again if they were
running before. Check with `make demo-ps`. If they are not there, `make demo-up`.
Documents that were being processed go on: the worker's timer queues them again.

### Google sign-in does not work

| What happens | Cause |
|---|---|
| No Google button | `GOOGLE_AUTH_ENABLED` is false, or `GET /auth/providers` says `"google": null` |
| The button shows, the popup says the origin is not allowed | The address of the server is missing in the "Authorized JavaScript origins" of the Google client |
| 401 `google_token_invalid` | `GOOGLE_CLIENT_ID` is not the client that the page used, or the clock of the server is wrong |
| 409 `account_exists` | The email has a password account. On purpose: nothing is linked |
| 503 `google_unavailable` | The server could not load Google's keys. `dc logs api \| grep google_keys` |

More: [google-sign-in.md](google-sign-in.md).

## What nobody has tried on the server

Written from the list in [demo-server.md](demo-server.md#what-was-checked-and-what-was-not).
The commands on this page were read from the Makefile, the Compose files and the
scripts. On the live server only the first start and a few uses by hand are recorded.

- A backup and a restore. Both were run on a developer's machine and in CI, not on the
  server.
- An update with a migration, and going back after one.
- Changing a secret on the running server.
- That a spending limit refuses a real call, and what the two limits are set to.
- A restart of the machine.
- The renewal of the certificate.
- A full disk, a container that runs out of memory, and Redis or ChromaDB going away
  under real use. The answers of the app to these are covered by tests with stand-ins.

There is **no monitoring and no alert**. Nothing on this page happens by itself. A
failed clean-up, a full disk or a reached limit is found by a person who looks.
