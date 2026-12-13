# Run `make <target>` from the repository root.
# Recipes avoid shell-specific syntax so they work on Windows, macOS and Linux.

.DEFAULT_GOAL := help
.PHONY: help install dev dev-backend dev-frontend test test-integration lint migrate \
	infra up watch down

UV := uv --directory backend run
NPM := npm --prefix frontend

help:
	@echo make install  - install backend and frontend dependencies
	@echo make dev      - run API and frontend with auto-reload
	@echo make test     - run all tests
	@echo make test-integration - test the running Docker stack
	@echo make lint     - run linters, format check, type checks and frontend build
	@echo make migrate  - apply database migrations, available from Phase 1.1
	@echo make infra    - start only Postgres and Redis, for use with make dev
	@echo make up       - build and start the full Docker stack
	@echo make watch    - start the full stack and copy code changes into it
	@echo make down     - stop the Docker stack and keep its data

install:
	uv --directory backend sync
	$(NPM) ci

# -j2 runs both servers at the same time. Ctrl+C stops them.
dev:
	$(MAKE) -j2 dev-backend dev-frontend

dev-backend:
	$(UV) uvicorn app.main:app --reload --reload-dir src --port 8000

dev-frontend:
	$(NPM) run dev

test:
	$(UV) pytest
	$(NPM) test

# Needs `make up` first.
test-integration:
	$(UV) pytest -m integration

lint:
	$(UV) ruff check
	$(UV) ruff format --check
	$(UV) mypy
	$(NPM) run lint
	$(NPM) run build

migrate:
	$(UV) alembic upgrade head

# --wait returns only when the containers are healthy, or fails if one is not.
infra:
	docker compose up --detach --wait postgres redis

up:
	docker compose up --build --detach --wait

watch:
	docker compose up --build --watch

down:
	docker compose down
