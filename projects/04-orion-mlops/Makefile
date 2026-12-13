SHELL := /bin/bash
.DEFAULT_GOAL := help

PYTHON ?= $(shell command -v python3.11 2>/dev/null || echo python3)
VENV ?= .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
DOCKER_IMAGE ?= orion-api:local
DOCKER_TEST_IMAGE ?= python:3.11-slim
COMPOSE ?= docker compose

.PHONY: help setup data train test coverage lint api smoke up down logs ps \
        compose-config docker-build docker-test docker-train k8s-render verify clean clean-stack

help: ## Muestra esta ayuda
	@awk 'BEGIN {FS = ":.*## "; printf "\nORION MLOps\n\nUso:\n  make <target>\n\nTargets:\n"} /^[a-zA-Z0-9_.-]+:.*## / {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo

$(VENV)/.installed: requirements.txt requirements-dev.txt
	@$(PYTHON) -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 11) else "ORION requiere Python 3.11 (scikit-learn 1.9 / MLflow 3.18); detectado " + sys.version.split()[0])'
	$(PYTHON) -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements-dev.txt
	@touch $@

setup: $(VENV)/.installed ## Crea .venv e instala dependencias fijadas
	@$(PY) --version

data: setup ## Genera data/churn.csv (seed 42, 6000 filas)
	PYTHONPATH=src $(PY) -m orion.data --rows 6000 --seed 42 --output data/churn.csv

train: setup ## Entrena, registra en MLflow local (sqlite) y guarda models/model
	PYTHONPATH=src $(PY) -m orion.train --rows 6000 --seed 42 --register --output-dir models/model

test: setup ## Ejecuta todos los tests (incluye integración MLflow)
	PYTHONPATH=src $(PY) -m pytest -q

coverage: setup ## Tests con cobertura y umbral 80%
	PYTHONPATH=src $(PY) -m pytest --cov=orion --cov-report=term-missing --cov-fail-under=80 -q

lint: setup ## Ruff: lint + formato
	$(VENV)/bin/ruff check src tests
	$(VENV)/bin/ruff format --check src tests

api: setup ## Sirve la API local en 127.0.0.1:8100 (requiere make train o MODEL_URI al registry)
	PYTHONPATH=src $(PY) -m orion.api

smoke: ## Prueba /ready, /model y /predict contra la API local
	./scripts/smoke_api.sh http://127.0.0.1:8100

up: ## Stack Docker completo: MLflow, trainer y API (puertos 5500/8100)
	$(COMPOSE) up -d --build --wait mlflow
	$(COMPOSE) --profile train run --rm trainer
	MODEL_URI="models:/orion-churn@champion" $(COMPOSE) up -d --build --wait api

down: ## Detiene el stack (conserva volúmenes)
	$(COMPOSE) down --remove-orphans

logs: ## Logs de MLflow y API
	$(COMPOSE) logs --tail=100 -f mlflow api

ps: ## Estado de servicios
	$(COMPOSE) ps

compose-config: ## Valida docker-compose.yml
	$(COMPOSE) config --quiet

docker-build: ## Construye la imagen de la API
	docker build -t $(DOCKER_IMAGE) .

docker-test: ## Tests dentro de python:3.11-slim (sin Docker daemon local para Python)
	docker run --rm \
		-v "$(CURDIR)":/work:ro \
		-v orion-pip-cache:/tmp/pip-cache \
		-w /work \
		--user "$$(id -u):$$(id -g)" \
		-e HOME=/tmp \
		-e PIP_CACHE_DIR=/tmp/pip-cache \
		-e PYTHONDONTWRITEBYTECODE=1 \
		$(DOCKER_TEST_IMAGE) \
		sh -c 'python -m venv /tmp/venv && /tmp/venv/bin/pip install -q -r requirements-dev.txt && PYTHONPATH=src /tmp/venv/bin/pytest -q -p no:cacheprovider'

docker-train: ## Entrena dentro de python:3.11-slim y escribe artefactos locales
	docker run --rm \
		-v "$(CURDIR)":/work \
		-v orion-pip-cache:/tmp/pip-cache \
		-w /work \
		--user "$$(id -u):$$(id -g)" \
		-e HOME=/tmp \
		-e PIP_CACHE_DIR=/tmp/pip-cache \
		-e PYTHONDONTWRITEBYTECODE=1 \
		$(DOCKER_TEST_IMAGE) \
		sh -c 'python -m venv /tmp/venv && /tmp/venv/bin/pip install -q -r requirements.txt && PYTHONPATH=src /tmp/venv/bin/python -m orion.train --rows 6000 --seed 42 --register --output-dir models/model'

k8s-render: ## Renderiza kustomize sin aplicar nada al cluster
	@command -v kubectl >/dev/null 2>&1 || { echo "kubectl no está instalado; revisa k8s/ manualmente."; exit 1; }
	kubectl kustomize k8s

verify: lint coverage ## Verificación local completa

clean: ## Borra artefactos locales generados (no toca el stack)
	rm -rf .venv .pytest_cache .ruff_cache .coverage htmlcov mlruns mlartifacts mlflow.db models data/churn.csv
	find . -type d -name __pycache__ -prune -exec rm -rf {} +

clean-stack: ## Borra contenedores y volúmenes del stack
	$(COMPOSE) down -v --remove-orphans
