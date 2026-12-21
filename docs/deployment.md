# Deployment: the production stack

Phase 10.1 built a second way to run DocuMind: `docker-compose.prod.yml`. It is for one
machine with Docker.

**Since 2026-12-21 it runs on a cloud machine at Azure**, with a Caddy container in front
for HTTPS (`docker-compose.demo.yml`). [demo-server.md](demo-server.md) has the facts of
that server, the steps to build it again, and what was checked on it.
[The open points of that server](#phase-103-the-server-and-the-blockers) are at the end of
this file.

Two earlier plans are kept here as history. Phase 10.3 first named Render: see
[the notes about Render](#render-what-does-not-carry-over). Then it named a free machine
at Oracle with a closed demo: the app can still be run that way, but the server is at
Azure, is paid from student credit, and is open for registration.

Development is untouched: `docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`
and `.env` are the same files as before, and the production stack has its own project
name, networks and volumes.

## The picture

```
browser ──> 127.0.0.1:8080 ──> frontend (nginx: the built page, security headers)
                                  │  /api/*   same address as the page, so no CORS
                                  ▼
                                 api ────────────┐
                                 worker ─────────┤──> postgres, redis, chroma
                                 migrate (once) ─┘    network "data": no way out, no ports
```

| Container | Image | User | Can be reached from | Can reach |
|---|---|---|---|---|
| `frontend` | `documind-frontend` (nginx 1.30, 30 MB) | 101 | the published port | only `api` |
| `api` | `documind-backend` | 10001 | only `frontend` and the data network | data services, internet |
| `worker` | `documind-backend` | 10001 | nobody (it listens on no port) | data services, internet |
| `migrate` | `documind-backend` | 10001 | nobody. Runs `alembic upgrade head` and ends | `postgres` |
| `postgres` | `postgres:16-alpine` | 70 | the data network | nothing |
| `redis` | `redis:7-alpine` | 999 | the data network | nothing |
| `chroma` | `documind-chroma` (ChromaDB 1.5.9) | 10002 | the data network | nothing |

## Files

| File | What it is |
|---|---|
| `docker-compose.prod.yml` | The stack. Project name `documind-prod` |
| `.env.prod.example` | The settings that are not secret. Copy to `.env.prod` |
| `backend/Dockerfile.prod` | API, worker and migrations. Two stages |
| `frontend/Dockerfile.prod` | Builds the page with Node, serves it with nginx. Two stages |
| `frontend/nginx/` | The nginx configuration: template, page headers, start-up check |
| `deploy/chroma/Dockerfile` | ChromaDB with a data folder that a non-root user owns |
| `docker-compose.demo.yml` | On top of the stack: Caddy for HTTPS. `make demo-...` uses both files |
| `.env.demo.example` | The settings of a closed demo server. Copy to `.env.demo` |
| `deploy/caddy/` | The image of Caddy and its `Caddyfile` |
| `.github/workflows/arm-images.yml` | Builds and starts the stack on ARM. Started by hand |
| `deploy/backup.sh`, `deploy/restore.sh` | Save and bring back all three stores together |
| `deploy/smoke.sh` | Asks the running stack whether it works and is locked down |
| `deploy/proxy-check/` | nginx with a stand-in API, for `make prod-proxy-check` |
| `backend/tools/make_secrets.py` | Creates the secret files |
| `backend/tools/proxy_check.py` | The stand-in API and the checks against nginx |
| `backend/tests/test_production_stack.py` | Fails if one of the rules below is broken |

## First start

```bash
cp .env.prod.example .env.prod     # then set HSTS_ENABLED (see below)
make prod-secrets                  # writes ./secrets, once
#   put the real OpenAI key into secrets/openai_api_key
make prod-build                    # builds the three images
make prod-proxy-check              # optional: checks nginx with a stand-in API, no cost
make prod-up                       # starts everything, waits until it is healthy
```

Then open `http://127.0.0.1:8080`. Other targets: `make prod-ps`, `make prod-logs`,
`make prod-smoke` (ten quick checks of the running stack), `make prod-down` (keeps the
data), `make prod-backup`, `make prod-restore from=...`.

**Always use the make targets.** They pass `--env-file .env.prod`. A bare
`docker compose -f docker-compose.prod.yml up` would read the `.env` of development.

If port 8080 is taken on the machine, set `PUBLISH_PORT` in `.env.prod`.

## Settings and secrets

A setting that is not secret is a variable in `.env.prod`. A secret is a file in
`./secrets`, one file per secret. Git ignores `.env.prod`, `secrets/` and `backups/`.

| File in `secrets/` | Who reads it | Who writes it |
|---|---|---|
| `postgres_password` | PostgreSQL, once, when its volume is empty | `make prod-secrets` (random) |
| `database_url` | API, worker, migrate | `make prod-secrets`, from the password above |
| `redis_password` | Redis and its health check | `make prod-secrets` (random) |
| `redis_url` | API, worker, migrate | `make prod-secrets`, from the password above |
| `jwt_secret` | API, worker, migrate | `make prod-secrets` (random) |
| `openai_api_key` | API, worker, migrate | **you**. Until then the app refuses to start |
| `tavily_api_key`, `langfuse_public_key`, `langfuse_secret_key` | API, worker, migrate | you, or leave empty: empty means "not used" |

How it works:

- Compose shows each file to a container as `/run/secrets/<name>`, read-only, and only to
  the containers that list it. nginx and ChromaDB get none.
- The app has `SECRETS_DIR=/run/secrets`. `app/core/config.py` then reads a setting from
  the file with its name if no variable has it. A variable still wins, so development and
  the tests work as before. Without `SECRETS_DIR`, no file is read.
- A secret in a file does not show in `docker inspect`, in the environment of the
  process, in the process list or in a log. This was checked for all six containers.
- `make prod-secrets` never changes a file that exists and never prints a value.

**Rights.** The containers do not run as root, so they must be allowed to read the files.
On Linux the folder is `0700` (only its owner can enter) and the files are `0444`. A
container gets one file, not the folder, so it can read it. Another user of the machine
cannot, because he cannot enter the folder. Checked on a Linux file system: user 10001
reads a `0444` file from a `0700` folder, cannot write it, and cannot read a `0600` file.
On Windows with Docker Desktop the files appear as owned by root and readable by all:
Windows drives have no Linux rights. Use Linux for a real server.

**Changing a secret**

| Secret | How |
|---|---|
| `openai_api_key`, Tavily, Langfuse | Replace the file, then `make prod-up` |
| `jwt_secret` | Replace the file, then `make prod-up`. Every user is logged out |
| `postgres_password` | First `ALTER USER documind PASSWORD '...'` in the database, then write the same value into `postgres_password` and `database_url`. The file alone changes nothing: PostgreSQL reads it only when its volume is empty |
| `redis_password` | Write the same value into `redis_password` and `redis_url`, then `make prod-up` |

A running container keeps the value that it read at its start, and Compose does not look
into a secret file. If `make prod-up` changes nothing after a new file, replace the
containers yourself. The commands are in
[runbook.md](runbook.md#keys-and-secrets). Changing a secret was not tried on a running
server.

## What protects each container

`backend/tests/test_production_stack.py` reads the compose file and fails if one of these
is missing.

| Rule | Why |
|---|---|
| A fixed user that is not root (`user:`) | A bug in the app is then a bug of a user with no rights |
| `read_only: true` | Nobody can change the code or install a tool. Only volumes and `/tmp` (memory) can be written |
| `cap_drop: [ALL]` | No special rights of root. The effective set was `0` in every container |
| `no-new-privileges` | No program can gain rights through setuid |
| `mem_limit`, `pids_limit` | One container cannot take the memory or the process table of the machine |
| Log rotation (5 × 10 MB) | Logs cannot fill the disk |
| `restart: unless-stopped` and a health check | A container that hangs is seen and comes back |
| Images named by tag **and** checksum | A build next month gets the same bytes. No `latest` |
| No port except nginx, on `127.0.0.1` by default | The database, Redis and ChromaDB cannot be reached from outside. ChromaDB has no login at all |
| Network `data` is `internal` | The data services cannot reach the internet |
| No secret in `environment` | See above |
| Only named volumes | No folder of the machine is shown to a container |

Fixed for production, whatever `.env.prod` says: `API_DOCS_ENABLED=false`,
`RATE_LIMIT_ENABLED=true`, `LOCAL_MODEL_ENABLED=false`. The same origin serves the page and
the API, so `CORS_ORIGINS` stays empty.

## Start order and health

1. `postgres`, `redis`, `chroma` start and must be healthy.
2. `migrate` runs `alembic upgrade head` and must end with code 0.
3. `api` and `worker` start. A failed migration means they never start, so new code never
   runs on old tables.
4. `frontend` starts when the API is healthy.

| Container | Health check |
|---|---|
| `postgres` | `pg_isready` on its network port |
| `redis` | `redis-cli ping` with the password from the file |
| `chroma` | `GET /api/v2/heartbeat` |
| `api` | `GET /api/v1/health` (checks the database and Redis) |
| `worker` | `arq --check`: reads the "I am alive" note that the worker writes to Redis |
| `frontend` | `GET /healthz`, answered by nginx itself |

## Who the visitor is (trusted proxy)

The login limits count per address. If a visitor could choose his address, they would
stop nobody. Three places work together:

1. **nginx writes the headers anew.** `X-Forwarded-For` and `X-Real-IP` are set to the
   address that nginx saw. `Forwarded` is removed. What the visitor sent under these
   names is thrown away. (`$proxy_add_x_forwarded_for` is not used: it would keep the
   visitor's forged start of the list.)
2. **The API believes only nginx.** nginx has a fixed address on the network `edge`
   (`FRONTEND_EDGE_IP`, default `10.90.0.2`), and Uvicorn gets exactly that address as
   `FORWARDED_ALLOW_IPS`. From every other address, the headers are ignored.
3. **Nobody else can talk to the API.** It has no published port.

`TRUSTED_PROXIES` is for a proxy in front of nginx (a load balancer, a hosting platform).
Only connections from these addresses may say who the visitor is and whether he used
HTTPS. Empty means nobody. Never set it wider than the proxy: everybody in that range can
then choose an address.

Checked on the running stack:

- Seven wrong logins through nginx, each with another forged `X-Forwarded-For`:
  `401 401 401 401 401 429 429`.
- The same from the worker container, straight to the API: the same result. A container
  that is not nginx is not believed.
- From the address of nginx: five wrong logins for visitor A, then visitor B gets `401`
  (his own count) and visitor A gets `429`. The API uses the address that nginx names.

## HTTPS and HSTS

Nothing in this stack speaks HTTPS. Put something in front that does: a reverse proxy on
the same machine (then keep `PUBLISH_ADDRESS=127.0.0.1`), or a load balancer. The server
at Azure uses the first way: `docker-compose.demo.yml` adds Caddy and sets both values
below ([demo-server.md](demo-server.md)).

HSTS tells a browser to use only HTTPS for this host for a year. Sent over plain HTTP on
`localhost` it could lock a developer out of other local apps, so two things must both be
true before nginx sends it:

- `HSTS_ENABLED=true`. It has no default: `make prod-up` stops until you decide.
- The visitor came by HTTPS. nginx knows that only from `X-Forwarded-Proto: https` of a
  proxy in `TRUSTED_PROXIES`. A visitor who writes that header himself is ignored.

nginx decides this alone, for the page and for the API (it removes the header that the
API sets). So with a proxy in front, set both `HSTS_ENABLED=true` and `TRUSTED_PROXIES`.

## The page headers

The API has had its headers since Phase 9. The page had none, because Vite served it.
Now nginx adds them (`frontend/nginx/page-headers.conf`):

- `Content-Security-Policy`: everything forbidden, then allowed by name. Scripts only
  from our own files and Google's sign-in script. The addresses for Google are the ones in
  [google-sign-in.md](google-sign-in.md).
- `style-src` allows inline styles. Checked in Chrome: without it, the `<style>` element
  that the dialog library adds while a dialog is open is blocked.
- `Cross-Origin-Opener-Policy: same-origin-allow-popups`, so the sign-in window of Google
  can answer the page.
- `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`,
  `Cross-Origin-Resource-Policy`.

Caching: files under `/assets/` have a checksum in their name and are kept for a year.
`index.html` is never used without asking the server. Every other address gets
`index.html`, so reloading `/documents` works. A missing file under `/assets/` is a 404,
never the page.

## Data, backup and restore

Four volumes: `postgres_data`, `redis_data`, `chroma_data`, `uploads_data`. Compose puts
the project name in front (`documind-prod_postgres_data`). `make prod-down` keeps them.
**Never run `down --volumes`.**

The database, the vectors and the files must be saved **together**, from the same
moment. A backup of only one is worth little: a row without its file, or vectors of a
document that the database no longer knows
([data-lifecycle.md](data-lifecycle.md), cases 3 and 4).

```bash
make prod-backup                                  # writes backups/documind-<UTC time>/
make prod-restore from=backups/documind-<UTC time>
```

`deploy/backup.sh` stops everything that can write (frontend, API, worker), dumps the
database with `pg_dump`, stops ChromaDB and packs its folder, packs the uploaded files,
writes a `MANIFEST` with the migration number and a checksum of each file, and starts the
app again, also if a step failed. The app is down for that time.

`deploy/restore.sh` replaces **everything**. It

1. refuses to run without `RESTORE_CONFIRM=replace-everything` (the make target sets it),
2. checks the checksums first, so a damaged backup changes nothing,
3. restores the database next to the old one and swaps them only when it is complete,
4. replaces the vectors and the files,
5. empties Redis (saved answers, counters and queued jobs belong to the old data; the app
   queues waiting work again from the database),
6. starts the app. The migrations bring an older backup up to date.

Redis is not in the backup. It holds nothing that cannot be built again.

Not done: backups are not made by a timer and are not copied to another machine. A backup
holds everything the app holds, so keep it as safe as the secrets.

## Updating

```bash
git pull
make prod-backup
make prod-build
make prod-up        # migrate runs first; API and worker are replaced
```

The base images are named by checksum, so they do not update by themselves. ffmpeg is
the exception: it comes from Debian without a fixed version, so each build gets the
repaired one. Rebuild regularly.

## What was checked in Phase 10.1

All of this ran on 2026-12-20 on a separate test project (`documind-prodtest`, own
volumes, throwaway secrets, an OpenAI key that is not real). No paid call was made.

| Check | Result |
|---|---|
| All containers healthy, `migrate` ended with 0 | yes |
| User of each container | postgres 70, redis 999, chroma 10002, api and worker 10001, nginx 101 |
| Write outside a volume | "Read-only file system" in all six |
| Capabilities, `NoNewPrivs` | `CapEff 0`, `NoNewPrivs 1` in all six |
| Secrets | readable by the container user, mounted read-only, not in inspect, env, process list or logs |
| Volumes | owned by the container user; API and worker can both write `uploads` |
| Data services reach the internet | no ("Network unreachable") |
| nginx reaches | only `api`. The names `postgres`, `redis`, `chroma`, `worker` are unknown to it |
| API docs | 404 |
| HSTS over plain HTTP | not sent, also with `HSTS_ENABLED=true` and a forged `https` header |
| Forged addresses against the login limit | see above |
| Upload of a blank PDF, worker, delete | 201, "no text", 204, then 404. The file was removed |
| Chrome on login, documents (with the delete dialog), chat | no policy violation, no console error |
| Reload on an app address | 200, same page |
| Streaming through nginx (stand-in API) | 5 events over 1.6 s. With buffering switched on, the same check fails |
| Body limit | 26 MB refused by nginx (413), 24 MB passes |
| Stop, remove, start again | all three stores identical |
| Backup, delete the data, restore | all three stores identical to the backup moment; junk added after the backup is gone; login works |
| Development after the test | six containers healthy, all seven tables identical to before |

Not checked in Phase 10.1: a real answer from OpenAI through this stack (no paid calls),
Google sign-in in production (it needs the public address), a real HTTPS proxy in front,
and a Linux server (the test machine is Windows with Docker Desktop). Since 2026-12-21 a
Linux server with real HTTPS answers real questions:
[demo-server.md](demo-server.md#what-was-checked-and-what-was-not) says what was tried on
it. A login with a real Google account is still not recorded.

Memory when idle: API 148 MB, worker 123 MB, PostgreSQL 49 MB, ChromaDB 15 MB, nginx
13 MB, Redis 4 MB.

### Image sizes

| | Development | Production | |
|---|---|---|---|
| Frontend | 725 MB (Node and all packages) | **30.4 MB** (nginx and the built files) | 24 times smaller |
| Backend | 1.73 GB | 1.67 GB | almost the same |
| ChromaDB | 826 MB | 826 MB | one empty folder added |

The backend did not shrink much, and that is the honest result. Two parts make up nearly
all of it: ffmpeg from Debian with its libraries (457 MB) and the Python packages
(634 MB: PyMuPDF 117, onnxruntime 78, numpy 73). The two stages removed `uv` (45 MB) and
nothing else of size, because the development image never had a compiler in it. A static
build of ffmpeg would save about 350 MB, but then its security repairs would be our job.
That was decided against in the plan.

## What CI checks on every change (Phase 10.2)

`.github/workflows/ci.yml` runs on every pull request, on every push to `main`, and by
hand. It deploys nothing and pushes no image. Six jobs, five of them side by side:

| Job (name on GitHub) | What it runs | Result of the first green run |
|---|---|---|
| Backend lint, format, types | `ruff check`, `ruff format --check`, `mypy` | clean, 239 files typed |
| Backend tests and coverage | unit tests, then PostgreSQL, Redis, ChromaDB, API and worker in Docker, then integration tests, then both coverage limits | 2173 unit tests, 81.59% alone; 516 integration tests; 97.99% together; all 36 service files at 80% or more |
| Frontend lint, tests, build | `npm ci`, ESLint, Vitest, `tsc` and `vite build` | 283 tests in 15 files |
| Frontend in a real browser | Playwright with the Chrome of the runner, made-up backend | 42 tests, Chrome 158 |
| Production images, nginx, stack start | the three production images, `make prod-proxy-check`, `make prod-up`, `make prod-smoke` | 33 nginx checks, 10 smoke checks; backend 1.15 GB, ChromaDB 640 MB, frontend 19.5 MB on Linux |
| CI passed | fails unless the five jobs above all ended with `success` | passed |

The newest run on `main` when this was written, run 50725199160 of 2026-12-21, after
Phase 10.3a and 10.3b: 2275 unit tests (81.97% alone), 541 integration tests, 98.05%
together, all 37 service files at 80% or more, 246 files typed, 295 frontend tests in 16
files, 42 browser tests, 33 nginx checks, and the smoke check passed.

The numbers in the table are from run 50647528502 of 2026-12-20, which took 5 minutes. The image
sizes are what `docker images` printed on the runner. They are smaller than in the table
above, which was measured with Docker Desktop on Windows. Why the two differ was not
looked into.

What keeps it safe on a public repository:

- No secret is used. The two values that Compose demands are made up and written in the
  file. No job can reach OpenAI.
- The token of a run can only read the code (`permissions: contents: read`).
- It runs on `pull_request`, never on `pull_request_target`.
- Every action is named by the checksum of a commit, with the version beside it.
- `backend/tests/test_ci_workflow.py` reads the workflow and fails if one of these rules
  is broken, if a job can be skipped, or if a failure can be hidden.

One name for the rule of the branch: **CI passed**. GitHub counts a required check that
was skipped as passed, so the five jobs are not required one by one. The last job always
runs and fails for a job that failed, was cancelled, was skipped or is missing.

To require it for `main` (a setting of the repository, done once by the owner):

```bash
gh api --method POST repos/Nitesh0164/DocuMind/branches/main/protection/required_status_checks/contexts -f "contexts[]=CI passed"
```

`.github/dependabot.yml` asks once a month for newer actions and Docker base images, and
each of its pull requests runs this workflow. It starts to work when the file is on
`main`.

## Render: what does not carry over

**Not used.** The first plan for Phase 10.3 was Render. An always-on set-up there costs
money every month, and this table shows the work it would need. The demo server runs the
compose file as it is. The table is kept for whoever wants a platform later.

This compose file cannot be used on Render as it is.

| Here | On Render | To do in 10.3 |
|---|---|---|
| **API and worker share the volume `uploads_data`** | **A disk belongs to one service. Two services cannot share one.** The API saves an upload, the worker must read it | The storage is behind an interface (`app/storage`), with only a local disk so far. Build an S3-type storage. It needs a new dependency, so it needs a decision first |
| ChromaDB in a container with a volume | No managed ChromaDB | A private service with its own disk. Never public: it has no login |
| PostgreSQL and Redis in containers | Managed PostgreSQL and Key Value | `DATABASE_URL` and `REDIS_URL` come from Render as variables. The app still reads variables first |
| Secrets as files | Secrets as variables, or secret files | Both work with the app as it is |
| nginx in front of the API, same origin | PLAN.md names a Static Site for the frontend | Decide: run the nginx image as a web service (same origin, these headers), or use a Static Site (then `CORS_ORIGINS`, the headers and `connect-src` must be set for two origins) |
| Nothing speaks HTTPS | Render adds HTTPS in front | `HSTS_ENABLED=true`. Find out which addresses Render's proxy uses before anything trusts `X-Forwarded-For` |
| `backup.sh` saves three stores in one stop | The database, the disk and the object storage are saved by three different products | Write down how to get three backups from the same moment, or accept the gap in writing |

## Deployment blockers

The numbers 1 to 8 are the cases of [data-lifecycle.md](data-lifecycle.md). The six that
were open after Phase 10.0 are 1, 2, 3, 4, 5 and 7.

| # | Blocker | After 10.1 | Still to do |
|---|---|---|---|
| 1 | Users cannot be deleted | **Open** | Its own step before 10.3: route, service, tests |
| 2 | One ChromaDB and one storage per database | **Held by structure here**: own project, own volumes, no ports, and a test that keeps it so | On Render it is a rule for people again. Write it into the 10.3 set-up |
| 3 | No sweep for files or vectors that no row knows | **Avoided**: production starts on empty volumes, and a restore brings all three stores from one moment | Open for data that is copied in from elsewhere |
| 4 | Backups of the three stores must match | **Done here**: one backup, one restore, checked with disposable data | Not on a timer, not copied off the machine. Open on Render (see above) |
| 5 | A `.part` file next to a living document | Accepted, unchanged | |
| 6 | Rows of `document_deletions` grow for ever | Accepted, unchanged | |
| 7 | A failed clean-up needs a person | **Open** | An alert on the log line `document_cleanup_gave_up`. Needs the log tools of the platform |
| 8 | The answer cache is not emptied on delete | Accepted. A restore empties Redis | |
| 9 | On Render the API and the worker cannot share a disk | **Open, new** | An S3-type storage. Needs a decision about the dependency |
| 10 | Nothing here speaks HTTPS | **Prepared**: HSTS switch, trusted proxies, the port on `127.0.0.1` | The proxy or platform in front |
| 11 | Google sign-in needs the public address | **Prepared**: the page policy has Google's addresses | Add the address to "Authorized JavaScript origins" of the client |
| 12 | ChromaDB has no login | **Held here**: no port, a network without a way out | A private service on Render |
| 13 | No CI | **Done** (Phase 10.2): `.github/workflows/ci.yml` is green on GitHub, run 50647528502. See "What CI checks on every change" above | Nothing: "CI passed" is a required check for `main` since the merge of Phase 10.2 |
| 14 | Nobody is told when a container is unhealthy or the disk is full | **Open** | Monitoring of the platform |
| 15 | Base images are fixed by checksum and do not update themselves | **Prepared** (Phase 10.2): `.github/dependabot.yml` asks monthly for actions and Docker images. It has not run yet, because it works only from `main` | After the merge, its first run must show that it finds `Dockerfile.prod` and the checksums. A regular rebuild is still by hand |

## Phase 10.3: the server and the blockers

The server is this stack on one machine at Azure, with `docker-compose.demo.yml` on top
([demo-server.md](demo-server.md)). It runs since 2026-12-21.

Steps 10.3a and 10.3b prepared a **closed** demo. The server runs **open**: registration,
Google sign-in, the agent and the web search are switched on. Some points that were closed
for a closed demo are therefore open again. This table is about the server as it runs.

| # | Blocker | For the server as it runs |
|---|---|---|
| 1 | Users cannot be deleted | **Open again.** It was deferred on 2026-12-20 for a closed demo, because nobody could register there. With registration on, people make accounts and upload files, and cannot delete the account. The owner can close an account (`app.manage set-active`) and remove its data by hand with the steps of [data-lifecycle.md](data-lifecycle.md). The owner must decide: build it, or close registration |
| 2 | One ChromaDB and one storage per database | Held by structure: own project, own volumes, own secrets, empty at the start |
| 3 | No sweep for files or vectors that no row knows | Avoided: the server started on empty volumes |
| 4 | Backups of the three stores must match | `make demo-backup` does it. Not run on the server yet, no timer is recorded, nothing is copied off the machine. It matters more now: the data is that of real visitors |
| 7 | A failed clean-up needs a person | Open. Every user can delete documents now. `make demo-logs` by hand, or the admin page |
| 9 | API and worker cannot share a disk on Render | Gone: one machine, one shared volume |
| 10 | Nothing here speaks HTTPS | **Done.** Caddy in front with a certificate from Let's Encrypt, 308 from plain HTTP, HSTS. Seen from outside on 2026-12-21. The first renewal of the certificate has not happened yet |
| 11 | Google sign-in needs the public address | Switched on, and the server offers Google. A login with a real Google account is not recorded as tried |
| 12 | ChromaDB has no login | Held: no port, a network without a way out |
| 13 | No CI | Done, and required for `main` |
| 14 | Nobody is told when a container is unhealthy or the disk is full | **Open.** Nothing is set up. Azure can send alerts for a machine and for the budget of the subscription |
| 15 | Base images do not update themselves | Dependabot asks monthly. Its pull requests are merged by hand, and the server gets them only with the next `git pull`, build and start |
| 16 | Anybody could make an account and spend money | **Open by choice.** The switch exists (10.3a), and registration is on. Only the spending limits and the OpenAI project hold the cost |
| 17 | A shared demo login would show every visitor the chats of the others | Built (10.3a), not in use: everybody has an account of their own |
| 18 | The spending limit was per account only | Built (10.3a): `DAILY_COST_LIMIT_TOTAL_USD`. **What it is set to on the server is not recorded.** Empty means no limit for the server as a whole, and on an open server one person can make several accounts |
| 19 | The images were never built or started on ARM | Done: the workflow "ARM images" passed on 2026-12-21 (run 50725324353) |
| 20 | The hosting ends with the student credit | **Open, new.** The machine is paid from the credit of Azure for Students. When the credit or its 12 months end, Azure switches it off. No budget alert is recorded |
| 21 | `make demo-smoke` expects a closed demo | Open, new, small. On the open server it ends with "registration is open on the demo server". Every line before it is still worth reading |
| 22 | A restart of the machine was never tried | Open, new. `restart: unless-stopped` should bring every container back. Nobody has seen it |
