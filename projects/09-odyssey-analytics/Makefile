SHELL := /bin/bash
.DEFAULT_GOAL := help

VENV := .venv
PYTHON := python3
DBT := $(VENV)/bin/dbt
PY := $(VENV)/bin/python
STAMP := $(VENV)/.odyssey-deps

DBT_TARGET ?= dev
DBT_ARGS := --target $(DBT_TARGET) --no-use-colors

export DBT_PROFILES_DIR := $(CURDIR)/odyssey
export DBT_SEND_ANONYMOUS_USAGE_STATS := false

.PHONY: help bootstrap build test docs serve-docs export verify lint clean deep-clean docker-build docker-run

help:
	@echo "ODYSSEY · analítica con dbt + BigQuery (diseño) + Power BI (artefactos)"
	@echo ""
	@echo "  make bootstrap     Crea .venv e instala dbt-core/dbt-duckdb pinned"
	@echo "  make build         dbt deps + dbt build local (DuckDB, target dev)"
	@echo "  make test          Construye y ejecuta todos los tests dbt"
	@echo "  make docs          Genera la documentación dbt (target/index.html)"
	@echo "  make serve-docs    Sirve la documentación en http://localhost:8080"
	@echo "  make export        Exporta marts a powerbi/exports/*.csv + manifest"
	@echo "  make verify        build + export (evidencia completa local)"
	@echo "  make lint          JSON, Python y shell syntax checks"
	@echo "  make clean         Borra target/logs de dbt (mantiene .venv y exports)"
	@echo "  make deep-clean    Borra .venv, target y exports generados"
	@echo "  make docker-build  Construye la imagen Python 3.11 (requiere daemon Docker)"
	@echo "  make docker-run    Ejecuta dbt build en un contenedor efímero"
	@echo ""
	@echo "  DBT_TARGET=bigquery permitiría apuntar a GCP, pero NO se ejecutó aquí."

$(STAMP): requirements.txt
	@test -d $(VENV) || $(PYTHON) -m venv $(VENV)
	$(VENV)/bin/pip install --upgrade pip
	$(VENV)/bin/pip install -r requirements.txt
	@touch $(STAMP)

bootstrap: $(STAMP)

build: $(STAMP)
	cd odyssey && ../$(DBT) deps --no-use-colors
	cd odyssey && ../$(DBT) build $(DBT_ARGS)

test: build
	cd odyssey && ../$(DBT) test $(DBT_ARGS)

docs: build
	cd odyssey && ../$(DBT) docs generate $(DBT_ARGS)
	@echo "Documentación: odyssey/target/index.html"

serve-docs: docs
	cd odyssey && ../$(DBT) docs serve --port 8080

export: build
	$(PY) scripts/export_marts.py

verify: build export
	@echo "Verificación local completa: build + tests + export."

lint: $(STAMP)
	$(PY) -m compileall -q scripts
	$(PY) -c "import json; json.load(open('powerbi/theme.json'))"
	$(PY) -c "import json; json.load(open('powerbi/exports/manifest.json'))"
	bash -n bigquery/create_scheduled_query.sh
	@echo "lint OK"

clean:
	cd odyssey && ../$(DBT) clean

deep-clean: clean
	rm -rf $(VENV)
	rm -f powerbi/exports/*.csv powerbi/exports/manifest.json
	@echo "deep-clean: .venv, target y exports eliminados"

docker-build:
	docker build -t odyssey-analytics:local .

docker-run:
	docker run --rm odyssey-analytics:local
