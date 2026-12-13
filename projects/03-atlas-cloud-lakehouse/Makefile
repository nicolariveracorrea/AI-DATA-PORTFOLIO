SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

BASE_PYTHON ?= python3
PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,$(BASE_PYTHON))
PYTEST ?= $(PYTHON) -m pytest
TF ?= terraform
TF_DIR := terraform

.PHONY: help venv fmt fmt-check init validate test local-demo spark-demo generate-data clean

help:
	@echo "ATLAS — objetivos disponibles"
	@echo "  make venv          Crea .venv e instala pytest"
	@echo "  make fmt           terraform fmt -recursive (TF=ruta si no está en PATH)"
	@echo "  make fmt-check     Verifica formato sin escribir"
	@echo "  make init          terraform init -backend=false"
	@echo "  make validate      init + terraform validate (no requiere credenciales)"
	@echo "  make test          pytest (incluye test Spark que se salta sin PySpark/Java)"
	@echo "  make local-demo    Pipeline puro sobre data/raw -> .local/atlas"
	@echo "  make spark-demo    Pipeline local con PySpark (si está instalado)"
	@echo "  make generate-data Regenera data/raw con semilla fija"
	@echo "  make clean         Borra .local y cachés; no toca Terraform state"

venv:
	$(BASE_PYTHON) -m venv .venv
	.venv/bin/pip install --upgrade pip
	.venv/bin/pip install -r requirements-dev.txt

fmt:
	$(TF) -chdir=$(TF_DIR) fmt -recursive

fmt-check:
	$(TF) -chdir=$(TF_DIR) fmt -check -recursive

init:
	$(TF) -chdir=$(TF_DIR) init -backend=false -input=false

validate: init
	$(TF) -chdir=$(TF_DIR) validate

test:
	$(PYTEST)

local-demo:
	$(PYTHON) scripts/run_local.py --engine pure --input data/raw --output .local/atlas --clean

spark-demo:
	$(PYTHON) scripts/run_local.py --engine spark --input data/raw --output .local/spark --clean

generate-data:
	$(PYTHON) scripts/generate_synthetic.py

clean:
	rm -rf .local .pytest_cache
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
