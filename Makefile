# Run `make <target>` from the repository root.
# Recipes avoid shell-specific syntax so they work on Windows, macOS and Linux.

.DEFAULT_GOAL := help
.PHONY: help install hooks dev dev-backend dev-frontend test test-integration test-all \
	lint migrate migration infra up watch down

UV := uv --directory backend run
NPM := npm --prefix frontend

help:
	@echo make install  - install backend and frontend dependencies
	@echo make hooks    - install the Git hook that checks every commit
	@echo make dev      - run API and frontend with auto-reload
	@echo make test     - run the tests that need no Docker, with coverage
	@echo make test-integration - test the running Docker stack
	@echo make test-all - run every test with coverage, needs make up first
	@echo make lint     - run linters, format check, type checks and frontend build
	@echo make migrate  - apply database migrations
	@echo make migration name=add_something - draft a migration from model changes
	@echo make infra    - start only Postgres, Redis and ChromaDB, for use with make dev
	@echo make up       - build and start the full Docker stack
	@echo make watch    - start the full stack and copy code changes into it
	@echo make down     - stop the Docker stack and keep its data

install:
	uv --directory backend sync
	$(NPM) ci
	$(MAKE) hooks

hooks:
	$(UV) pre-commit install

# -j2 runs both servers at the same time. Ctrl+C stops them.
dev:
	$(MAKE) -j2 dev-backend dev-frontend

dev-backend:
	$(UV) uvicorn app.main:app --reload --reload-dir src --port 8000

dev-frontend:
	$(NPM) run dev

test:
	$(UV) pytest --cov
	$(NPM) test

# Needs `make up` first.
test-integration:
	$(UV) pytest -m integration

# Needs `make up` first. The -m replaces the "not integration" in pyproject.toml.
test-all:
	$(UV) pytest --cov -m "integration or not integration"
	$(NPM) test

lint:
	$(UV) ruff check --config pyproject.toml . ../evals ../finetune ../sample_data
	$(UV) ruff format --check --config pyproject.toml . ../evals ../finetune ../sample_data
	$(UV) mypy
	$(NPM) run lint
	$(NPM) run build

migrate:
	$(UV) alembic upgrade head

# Always read the new file before applying it. Alembic does not notice everything.
migration:
	$(UV) alembic revision --autogenerate -m "$(name)"

# --wait returns only when the containers are healthy, or fails if one is not.
infra:
	docker compose up --detach --wait postgres redis chroma

up:
	docker compose up --build --detach --wait

watch:
	docker compose up --build --watch

down:
	docker compose down
