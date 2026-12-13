SHELL := /bin/bash
PYTHON ?= python3
COMPOSE ?= docker compose
COMPOSE_ENV ?= .env.example

.DEFAULT_GOAL := help

.PHONY: help env up down clean ps logs demo seed healthcheck check \
	tools test test-bash test-exporter test-dashboard test-compose test-prometheus \
	lint validate

help:
	@printf 'CHRONOS — observabilidad ETL y host\n\n'
	@printf 'Uso:\n'
	@printf '  make env          Crear .env desde .env.example (no sobreescribe)\n'
	@printf '  make demo         Generar datos sintéticos y estado ETL de demo\n'
	@printf '  make up           Levantar Prometheus, Grafana, Alertmanager y exporter\n'
	@printf '  make down         Detener el stack (conserva volúmenes)\n'
	@printf '  make clean        Detener y eliminar volúmenes del stack\n'
	@printf '  make check        Probar endpoints locales del stack\n'
	@printf '  make test         Ejecutar todos los tests disponibles\n'
	@printf '  make lint         Sintaxis Bash/Python y JSON\n'
	@printf '  make tools        Descargar promtool/amtool en .tools/ (opcional)\n'
	@printf '  make logs         Ver logs del stack\n'

env:
	@if [[ ! -f .env ]]; then cp .env.example .env; printf 'Creado .env (revisar GRAFANA_ADMIN_PASSWORD).\n'; else printf '.env ya existe.\n'; fi

seed:
	@./scripts/seed_demo.sh

healthcheck:
	@./scripts/etl_healthcheck.sh

demo: seed
	@./scripts/etl_healthcheck.sh --quiet; rc=$$?; \
	if [[ $$rc -ne 0 ]]; then printf 'Demo generada con exit %s (incluye jobs fallidos a propósito).\n' "$$rc"; fi

up: env
	$(COMPOSE) up -d --build
	@printf '\nGrafana:      http://localhost:13000 (admin / GRAFANA_ADMIN_PASSWORD)\n'
	@printf 'Prometheus:   http://localhost:19090\n'
	@printf 'Alertmanager: http://localhost:19093\n'
	@printf 'Exporter:     http://localhost:19100/metrics\n'

down:
	$(COMPOSE) down

clean:
	$(COMPOSE) down -v --remove-orphans

ps:
	$(COMPOSE) ps

logs:
	$(COMPOSE) logs -f --tail=100

check:
	@printf 'exporter:    '; curl -fsS http://127.0.0.1:19100/healthz; printf '\n'
	@printf 'prometheus:  '; curl -fsS http://127.0.0.1:19090/-/ready; printf '\n'
	@printf 'alertmanager:'; curl -fsS http://127.0.0.1:19093/-/ready; printf '\n'
	@printf 'grafana:     '; curl -fsS http://127.0.0.1:13000/api/health; printf '\n'

tools:
	@./scripts/setup_tools.sh

test: test-bash test-exporter test-dashboard test-compose test-prometheus

test-bash:
	@for script in scripts/*.sh tests/*.sh; do bash -n "$$script" || exit 1; done
	@bash tests/test_etl_healthcheck.sh

test-exporter:
	@PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m unittest discover -s exporter/tests -v

test-dashboard:
	@PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m unittest discover -s tests -v

test-compose:
	@if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then \
		docker compose --env-file $(COMPOSE_ENV) config -q && printf 'OK: docker compose config\n'; \
	else \
		printf 'SKIP: docker compose no disponible\n'; \
	fi

test-prometheus:
	@./scripts/validate_prometheus.sh

lint:
	@for script in scripts/*.sh tests/*.sh; do bash -n "$$script" || exit 1; done
	@PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m py_compile scripts/healthcheck_json.py exporter/chronos_exporter.py
	@$(PYTHON) -c 'import json,pathlib; files=[p for p in pathlib.Path(".").rglob("*.json") if p.name != "invalid.json"]; [json.load(open(p, encoding="utf-8")) for p in files]; print(f"OK: {len(files)} archivos JSON")'
	@printf 'OK: sintaxis Bash y Python\n'

validate: test-prometheus test-compose
