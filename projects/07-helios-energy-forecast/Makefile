SHELL := /bin/bash
PYTHON ?= python3
VENV ?= .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
IMAGE ?= helios-energy-forecast

.DEFAULT_GOAL := help

.PHONY: help venv data train quick-train test api export-bi all lint clean \
        docker-build docker-test docker-train docker-api

help:
	@echo "HELIOS — Pronóstico de consumo energético"
	@echo ""
	@echo "  make venv         crea .venv e instala requirements-dev.txt"
	@echo "  make data         genera 2.5 años de consumo sintético horario"
	@echo "  make train        entrena GRU por región y publica métricas"
	@echo "  make quick-train  entrenamiento corto (1 región, 240 días, 2 epochs)"
	@echo "  make test         pytest (incluye tests TF si está instalado)"
	@echo "  make api          uvicorn en 127.0.0.1:8000"
	@echo "  make export-bi    CSV star schema + manifiesto para Power BI"
	@echo "  make all          data + train + export-bi"
	@echo "  make docker-build construye la imagen Python 3.11 + TF CPU"
	@echo "  make docker-test  construye target test y ejecuta pytest"
	@echo "  make docker-train entrenamiento quick dentro de Docker"
	@echo "  make docker-api   API en Docker (puerto 8000)"
	@echo "  make clean        elimina datos/artefactos generados y caches"

$(PY):
	$(PYTHON) -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements-dev.txt

venv: $(PY)

data: $(PY)
	$(PY) scripts/generate_data.py

train: $(PY)
	$(PY) scripts/train.py

quick-train: $(PY)
	$(PY) scripts/train.py --quick

test: $(PY)
	$(PY) -m pytest

api: $(PY)
	$(PY) -m uvicorn helios.api.main:app --app-dir src --host 127.0.0.1 --port 8000

export-bi: $(PY)
	$(PY) scripts/export_powerbi.py

all: data train export-bi

lint: $(PY)
	$(PY) -m compileall -q src scripts tests

clean:
	rm -rf data/raw models/regions models/registry.json models/metrics.json \
		powerbi/exports .pytest_cache src/helios/__pycache__ tests/__pycache__

docker-build:
	docker build --target runtime -t $(IMAGE):latest .

docker-test:
	docker build --target test -t $(IMAGE):test .
	docker run --rm --tmpfs /tmp:rw,size=1g $(IMAGE):test python -m pytest -q -p no:cacheprovider

docker-train:
	mkdir -p .tmp/docker_models
	docker run --rm --user "$$(id -u):$$(id -g)" -e HOME=/tmp \
		-e HELIOS_POWERBI_DIR=/tmp/powerbi \
		-v "$$(pwd)/data:/app/data" -v "$$(pwd)/.tmp/docker_models:/app/models" \
		$(IMAGE):latest python scripts/train.py --quick

docker-api:
	docker run --rm -p 8000:8000 -v "$$(pwd)/models:/app/models" $(IMAGE):latest
