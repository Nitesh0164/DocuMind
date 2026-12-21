# Run `make <target>` from the repository root.
# Recipes avoid shell-specific syntax so they work on Windows, macOS and Linux.

.DEFAULT_GOAL := help
.PHONY: help install hooks dev dev-backend dev-frontend test test-integration test-all \
	coverage-services lint migrate migration infra up up-backend watch down \
	prod-secrets prod-build prod-up prod-down prod-ps prod-logs prod-backup prod-restore \
	prod-proxy-check prod-smoke prod-account prod-password prod-seed \
	demo-build demo-up demo-down demo-ps demo-logs demo-backup demo-smoke \
	demo-account demo-password demo-seed

UV := uv --directory backend run
# Every file in app/services must be tested at least this much, in percent. The total of
# all files has its own limit: fail_under in backend/pyproject.toml.
SERVICES_MIN_COVERAGE := 80
NPM := npm --prefix frontend
# Production. Always with --env-file: without it, Compose would read the .env of
# development. docs/deployment.md explains every target.
PROD_ENV_FILE ?= .env.prod
# The backup scripts read it from their environment.
export PROD_ENV_FILE
# A second Compose file on top of the first. Empty everywhere but on the demo server.
PROD_EXTRA_FILE ?=
export PROD_EXTRA_FILE
PROD := docker compose --env-file $(PROD_ENV_FILE) -f docker-compose.prod.yml \
	$(if $(PROD_EXTRA_FILE),-f $(PROD_EXTRA_FILE))
# The demo server: the production targets with its settings and with Caddy in front.
DEMO := $(MAKE) PROD_ENV_FILE=.env.demo PROD_EXTRA_FILE=docker-compose.demo.yml
PROXY_CHECK := docker compose -f deploy/proxy-check/docker-compose.yml

help:
	@echo make install  - install backend and frontend dependencies
	@echo make hooks    - install the Git hook that checks every commit
	@echo make dev      - run API and frontend with auto-reload
	@echo make test     - run the tests that need no Docker, with coverage
	@echo make test-integration - test the running Docker stack
	@echo make test-all - run every test with coverage, needs make up first
	@echo make coverage-services - check the coverage of each service file after make test-all
	@echo make lint     - run linters, format check, type checks and frontend build
	@echo make migrate  - apply database migrations
	@echo make migration name=add_something - draft a migration from model changes
	@echo make infra    - start only Postgres, Redis and ChromaDB, for use with make dev
	@echo make up       - build and start the full Docker stack
	@echo make up-backend - the same without the frontend, enough for make test-integration
	@echo make watch    - start the full stack and copy code changes into it
	@echo make down     - stop the Docker stack and keep its data
	@echo make prod-secrets - production: create the secret files in ./secrets, once
	@echo make prod-build   - production: build the three images
	@echo make prod-up      - production: start the stack from .env.prod and ./secrets
	@echo make prod-down    - production: stop the stack and keep its data
	@echo make prod-ps      - production: show the containers and their health
	@echo make prod-logs    - production: follow the logs
	@echo make prod-backup  - production: save database, vectors and files together
	@echo make prod-restore from=backups/NAME - production: replace all data by a backup
	@echo make prod-proxy-check - check the production nginx with a stand-in API, no cost
	@echo make prod-smoke   - production: ask the running stack if it works and is locked down
	@echo make prod-account email=.. name=.. role=user/admin/demo - production: make an account
	@echo make prod-password email=.. - production: give an account a new password
	@echo make prod-seed email=..     - production: give the sample PDFs to an account
	@echo make demo-up      - demo server: the stack with HTTPS in front, see docs/demo-server.md
	@echo make demo-build, demo-down, demo-ps, demo-logs, demo-backup, demo-smoke,
	@echo "     demo-account, demo-password, demo-seed - demo server: as the prod- targets"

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
# Then each service file is checked alone, so a good total cannot hide a badly tested one.
test-all:
	$(UV) pytest --cov -m "integration or not integration"
	$(MAKE) coverage-services
	$(NPM) test

# Reads what the last `pytest --cov` measured. Only after test-all: many services work on
# PostgreSQL and Redis, so the tests without Docker cannot reach them.
coverage-services:
	$(UV) python tools/service_coverage.py --min $(SERVICES_MIN_COVERAGE)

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

# Two integration tests ask the running API and the running worker. CI starts this.
up-backend:
	docker compose up --build --detach --wait postgres redis chroma api worker

watch:
	docker compose up --build --watch

down:
	docker compose down

# --- Production (docker-compose.prod.yml). Nothing here touches the development stack. ---

# Never changes a file that exists.
prod-secrets:
	$(UV) python tools/make_secrets.py ../secrets

prod-build:
	$(PROD) build

# No --build: production runs the images that prod-build made, nothing newer by accident.
prod-up:
	$(PROD) up --detach --wait --no-build

# Keeps the volumes. Never add --volumes here: that deletes the data.
prod-down:
	$(PROD) down

prod-ps:
	$(PROD) ps

prod-logs:
	$(PROD) logs --follow --tail 100

# The app is down while the backup runs. Needs a shell (on Windows: Git Bash).
prod-backup:
	sh deploy/backup.sh backups

# The script refuses to run without this word. Naming the backup with from= is the "yes".
prod-restore: export RESTORE_CONFIRM := replace-everything
prod-restore:
	sh deploy/restore.sh "$(from)"

# Needs prod-build first. Starts nginx with a stand-in for the API, asks it, removes it.
prod-proxy-check:
	$(PROXY_CHECK) up --detach --wait
	$(UV) python tools/proxy_check.py check
	$(PROXY_CHECK) down

# Needs prod-up first. With another port: make prod-smoke url=http://127.0.0.1:8088
prod-smoke:
	sh deploy/smoke.sh $(url)

# --- Accounts (the stack must be running). docs/demo-server.md ---

# Asks for the password twice and does not show it. It is never an argument: arguments
# stay in the history of the shell and in the list of processes.
#   make prod-account email=me@example.com name="My Name" role=admin
prod-account:
	$(PROD) exec api python -m app.manage create-account \
		--email "$(email)" --name "$(name)" --role "$(role)"

#   make prod-password email=me@example.com
prod-password:
	$(PROD) exec api python -m app.manage set-password --email "$(email)"

# Gives the PDFs in sample_data/ to an account, each once. The worker then reads them,
# and that asks OpenAI for embeddings: a small paid call for every new file.
#   make prod-seed email=demo@example.com
prod-seed:
	$(PROD) run --rm --no-deps --volume ./sample_data:/samples:ro api \
		python -m app.manage seed --email "$(email)" --folder /samples

# --- The demo server: .env.demo and docker-compose.demo.yml on top. ---

demo-build:
	$(DEMO) prod-build

demo-up:
	$(DEMO) prod-up

demo-down:
	$(DEMO) prod-down

demo-ps:
	$(DEMO) prod-ps

demo-logs:
	$(DEMO) prod-logs

demo-backup:
	$(DEMO) prod-backup

# First through nginx on the machine itself, then from outside: make demo-smoke url=https://NAME
demo-smoke:
	$(DEMO) prod-smoke url=$(url)

demo-account:
	$(DEMO) prod-account email="$(email)" name="$(name)" role="$(role)"

demo-password:
	$(DEMO) prod-password email="$(email)"

demo-seed:
	$(DEMO) prod-seed email="$(email)"
