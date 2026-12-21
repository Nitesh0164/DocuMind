\# DocuMind — build plan



\## Product

Users sign up, upload PDFs, images and videos, and chat with them. Answers

cite exact sources (file + page / image / video timestamp). Users can switch

between GPT-4o-mini and my fine-tuned Qwen2.5-1.5B, and turn on an agent that

uses tools. Admin sees usage and cost.



\## Phases (each phase = one git branch + PR)



Phase 0 — Scaffold (feat/scaffold)

0.1 Monorepo: backend/ (FastAPI, src layout, pyproject + uv), frontend/ (Vite

&#x20;   React TS), evals/, finetune/, docs/, .github/. Makefile with dev, test,

&#x20;   lint, migrate, up, down targets.

0.2 docker-compose.yml: postgres, redis, api, worker, frontend.

0.3 Core: config, structlog JSON logging with request\_id middleware, exception

&#x20;   handlers, /api/v1/health (checks DB + Redis).

0.4 Tooling: pre-commit (ruff, mypy, eslint), .gitignore, .env.example,

&#x20;   pytest setup with coverage, test DB fixture.



Phase 1 — Database + auth (feat/auth)

1.1 SQLAlchemy async models: User, Document, Chunk metadata, ChatSession,

&#x20;   Message, UsageLog. Alembic migrations.

1.2 Auth: register, login (JWT access + refresh), password hashing (argon2),

&#x20;   roles: user / admin. Dependency get\_current\_user.



Phase 2 — LLM layer (feat/llm-layer)

2.1 LLMProvider protocol; OpenAIProvider with retries (tenacity), timeout,

&#x20;   token + cost calculation, Langfuse tracing, UsageLog rows.

2.2 Prompt registry with versions. Daily cost guard per user (block when

&#x20;   over limit).



Phase 3 — Ingestion + RAG (feat/rag)

3.1 Upload API: validate type + size (PDF/PNG/JPG/MP4, max 20 MB, video max

&#x20;   3 min), storage interface, Document status (queued/processing/ready/failed).

3.2 arq worker job: PDF -> page text (PyMuPDF) -> chunks (512 / 64 overlap) ->

&#x20;   embeddings -> ChromaDB with metadata {owner\_id, doc\_id, filename, page,

&#x20;   type}. Idempotent: skip if file hash already indexed.

3.3 Retrieval: top-5 filtered by owner\_id, answer prompt that forces

&#x20;   citations, refusal when nothing relevant. POST /api/v1/chat with

&#x20;   streaming (Server-Sent Events). Save messages to ChatSession.



Phase 4 — Evals (feat/evals)

4.1 evals/questions.json (20 Q\&A from my sample\_data, I will review).

4.2 run\_evals.py: correctness (LLM-as-judge 1-5 rubric), citation hit rate,

&#x20;   refusal accuracy, p50/p95 latency, cost. Results to evals/results/<date>.json

&#x20;   + printed table. Record baseline, then one experiment (chunk size or top-k).



Phase 5 — Frontend (feat/frontend)

5.1 Auth pages, protected routes, token refresh, API client (src/api) with

&#x20;   TanStack Query, base URL from VITE\_API\_URL.

5.2 App layout: sidebar (upload with drag-and-drop, document list with live

&#x20;   status, model toggle, agent toggle), chat with streaming answers, source

&#x20;   cards, latency + cost per answer. Loading, empty and error states.



Phase 6 — Multimodal (feat/multimodal)

6.1 Images: gpt-4o-mini vision description -> indexed as type=image;

&#x20;   thumbnails in source cards.

6.2 Video: ffmpeg audio + 1 frame / 5 s, skip near-duplicates (imagehash),

&#x20;   transcription (gpt-4o-mini-transcribe) with timestamps, frame captions,

&#x20;   30 s windows indexed as type=video with start/end. Player in UI jumps

&#x20;   to the cited timestamp.



Phase 7 — Fine-tuning (feat/finetune)

7.1 make\_dataset.py: \~300 Q\&A pairs from my chunks (chat format, with

&#x20;   citations), 90/10 split, JSONL.

7.2 train\_colab.ipynb: Unsloth, Qwen2.5-1.5B-Instruct 4-bit, LoRA r=16,

&#x20;   1-2 epochs, eval base vs fine-tuned, push to Hugging Face.

7.3 LocalProvider implementing LLMProvider; model toggle works; evals compare

&#x20;   both models.



Phase 8 — Agent (feat/agent)

8.1 Function-calling loop (max 5 steps, timeout): search\_documents,

&#x20;   summarize\_document, generate\_report, web\_search (Tavily). Steps streamed to

&#x20;   UI and traced in Langfuse.



Phase 9 — Production hardening (feat/hardening)

9.1 Rate limiting (own async limiter on Redis: atomic Lua fixed-window counters; not

&#x20;   slowapi, which blocks the event loop), answer cache in Redis, security headers,

&#x20;   strict CORS, upload virus-safe checks (MIME sniffing), pagination.

9.2 Admin page: users, documents, cost per day (from UsageLog).

9.3 Test coverage >= 80% on backend services.



Phase 10 — Ship (feat/ship)

10.0 Before the public deployment: let users delete their own documents (the row,

&#x20;    the file, the vectors). No route does this today, so a user who has reached

&#x20;    the limit of 50 documents (Phase 9.1c) cannot add files any more.

10.1 Production Dockerfiles (multi-stage, non-root), compose for prod.

10.2 GitHub Actions: backend (ruff, mypy, pytest + coverage), frontend (lint,

&#x20;    test, build), docker build; run on PRs and main.

10.3 Deploy on one cloud VM: the production compose stack as it is, Caddy and a

&#x20;    free DuckDNS name for HTTPS, an optional closed demo mode (no registration,

&#x20;    read-only demo role, total cost limit). Done on 2026-12-21 on Azure for

&#x20;    Students: paid from student credit, so not free for ever. The first plan

&#x20;    was Render. It was not used: see docs/deployment.md.



Phase 11 — Docs + demo (docs/readme)

11.1 README: pitch, badges, live link, demo video, Mermaid architecture,

&#x20;    features, stack, eval tables (real numbers only), local setup in 3

&#x20;    commands, design decisions, limitations, roadmap.

11.2 docs/: architecture.md, api.md, runbook.md (deploy, rotate keys, debug).

&#x20;    Done on 2026-12-21. Written from the code, with the limitations in

&#x20;    each guide. The runbook's commands were not tried on the live server.

