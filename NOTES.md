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

- [ ] 0.1 Monorepo structure + Makefile
- [ ] 0.2 docker-compose: postgres, redis, api, worker, frontend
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
