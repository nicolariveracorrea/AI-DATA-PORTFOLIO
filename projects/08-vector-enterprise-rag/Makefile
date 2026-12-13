SHELL := /bin/bash
PYTHON ?= python3
VENV ?= .venv
PIP := $(VENV)/bin/pip
PY := $(VENV)/bin/python
COMPOSE ?= docker compose
TEST_DATABASE_URL ?= postgresql://vector:vector_dev_password@localhost:5433/vector

.PHONY: install test test-cov lint format up down logs ingest ingest-force ingest-local api demo eval eval-st integration clean verify

$(VENV)/.installed: requirements.txt requirements-dev.txt
	$(PYTHON) -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements-dev.txt
	touch $(VENV)/.installed

install: $(VENV)/.installed

test: install
	$(PY) -m pytest -q

test-cov: install
	$(PY) -m pytest --cov=app --cov-report=term-missing -q

lint: install
	$(VENV)/bin/ruff check app tests

format: install
	$(VENV)/bin/ruff format app tests

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f api

ingest:
	$(COMPOSE) exec -T api python -m app.ingest --docs-dir /app/data/docs

ingest-force:
	$(COMPOSE) exec -T api python -m app.ingest --docs-dir /app/data/docs --force

ingest-local: install
	$(PY) -m app.ingest --docs-dir data/docs

api: install
	$(PY) -m uvicorn app.api:app --host 127.0.0.1 --port 8088

demo: install
	STORE_BACKEND=memory EMBEDDING_BACKEND=hash MIN_SIMILARITY=0.12 AUTO_INGEST=true \
		$(PY) -m uvicorn app.api:app --host 127.0.0.1 --port 8088

eval: install
	MIN_SIMILARITY=0.12 $(PY) -m app.evaluate --embedding-backend hash

eval-st: install
	$(PY) -m app.evaluate --embedding-backend sentence-transformers

integration: install
	TEST_DATABASE_URL="$(TEST_DATABASE_URL)" \
		$(PY) -m pytest -m integration -q

verify: lint test eval

clean:
	rm -rf $(VENV) .pytest_cache .ruff_cache htmlcov .coverage
