# Run `make <target>` from the repository root.
# Recipes avoid shell-specific syntax so they work on Windows, macOS and Linux.

.DEFAULT_GOAL := help
.PHONY: help install dev dev-backend dev-frontend test lint migrate up down

UV := uv --directory backend run
NPM := npm --prefix frontend

help:
	@echo make install  - install backend and frontend dependencies
	@echo make dev      - run API and frontend with auto-reload
	@echo make test     - run all tests
	@echo make lint     - run linters, format check, type checks and frontend build
	@echo make migrate  - apply database migrations, available from Phase 1.1
	@echo make up       - start the Docker stack, available from Phase 0.2
	@echo make down     - stop the Docker stack, available from Phase 0.2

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

lint:
	$(UV) ruff check
	$(UV) ruff format --check
	$(UV) mypy
	$(NPM) run lint
	$(NPM) run build

migrate:
	$(UV) alembic upgrade head

up:
	docker compose up --build --detach

down:
	docker compose down
