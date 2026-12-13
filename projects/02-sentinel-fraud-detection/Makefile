SHELL := /bin/bash
.DEFAULT_GOAL := help

VENV := .venv
PYTHON ?= $(if $(wildcard $(VENV)/bin/python),$(VENV)/bin/python,python3)

export PYTHONPATH := src

ROWS ?= 30000
SEED ?= 42
FRAUD_RATE ?= 0.018
API_PORT ?= 8000
KAFKA_HOST_PORT ?= 19092

.PHONY: help install data train test lint serve up down logs ps docker-test docker-train kafka-demo kafka-alerts test-kafka clean

help: ## Show available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install: ## Create .venv and install pinned runtime + test dependencies
	python3 -m venv $(VENV)
	$(VENV)/bin/python -m pip install --upgrade pip
	$(VENV)/bin/python -m pip install -r requirements-dev.txt

data/transactions.csv:
	$(PYTHON) -m sentinel.generate --rows $(ROWS) --seed $(SEED) --target-fraud-rate $(FRAUD_RATE) --output-dir data

data/transactions.parquet: data/transactions.csv
	@test -f $@ || $(PYTHON) -m sentinel.generate --rows $(ROWS) --seed $(SEED) --target-fraud-rate $(FRAUD_RATE) --output-dir data

data: data/transactions.parquet ## Generate the reproducible CSV + Parquet dataset

train: data/transactions.csv ## Train XGBoost, tune threshold, write model + metadata
	$(PYTHON) -m sentinel.train --data data/transactions.csv --model-dir models --seed $(SEED)

test: ## Run pytest locally (no Kafka required)
	$(PYTHON) -m pytest

lint: ## Run ruff if installed
	$(PYTHON) -m ruff check src tests

serve: ## Serve the API locally on port 8000
	$(PYTHON) -m uvicorn sentinel.api.main:app --host 127.0.0.1 --port $(API_PORT)

up: ## Build and start Kafka + API + consumer (ports 19092/18000)
	docker compose up -d --build
	@echo "API:   http://localhost:$${SENTINEL_API_PORT:-18000}/docs"
	@echo "Kafka: localhost:$${KAFKA_HOST_PORT:-19092}"
	@test -f models/model_metadata.json || echo "WARN: no model artifact; API starts degraded. Run 'make train'."

down: ## Stop containers and delete the Kafka volume
	docker compose --profile tools down -v --remove-orphans

logs: ## Follow API and consumer logs
	docker compose logs -f api consumer

ps: ## Show container status
	docker compose ps

docker-test: ## Build the Python 3.11 test stage and run pytest in Docker
	docker build --target test -t sentinel-fraud-test .
	docker run --rm sentinel-fraud-test

docker-train: data/transactions.csv ## Train inside the Python 3.11 image, writing to ./models
	docker build --target runtime -t sentinel-fraud-api:local .
	docker run --rm --user "$$(id -u):$$(id -g)" -e HOME=/tmp \
		-v "$(CURDIR)/data:/app/data" -v "$(CURDIR)/models:/app/models" \
		sentinel-fraud-api:local \
		python -m sentinel.train --data /app/data/transactions.csv --model-dir /app/models

kafka-demo: ## Send 25 known-fraud transactions through the running broker
	docker compose --profile tools run --rm producer

kafka-alerts: ## Print the first alerts from the fraud.alerts topic
	docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
		--bootstrap-server localhost:9092 --topic fraud.alerts \
		--from-beginning --max-messages 5 --timeout-ms 15000

test-kafka: ## Run the optional broker integration test (requires make up)
	SENTINEL_KAFKA_INTEGRATION=1 KAFKA_BOOTSTRAP_SERVERS=localhost:$${KAFKA_HOST_PORT:-19092} \
		$(PYTHON) -m pytest -m kafka tests/test_kafka_integration.py

clean: ## Remove caches and the local virtualenv (keeps data/models)
	rm -rf .pytest_cache .ruff_cache __pycache__ src/**/__pycache__ tests/__pycache__
	rm -rf $(VENV)
