SHELL := /bin/bash

MAVEN_IMAGE ?= maven:3.9-eclipse-temurin-21
JAVA21_HOME ?= /usr/lib/jvm/java-21-openjdk
COMPOSE ?= docker compose
BASE_URL ?= http://localhost:18080

.PHONY: help env up down wait logs ps build test test-local it it-local package smoke clean

help: ## Muestra los objetivos disponibles
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

env: .env ## Crea .env desde .env.example si no existe
.env:
	cp .env.example .env
	@echo "Creado .env con valores de desarrollo. Revísalo antes de exponer el stack."

up: env ## Construye y levanta Postgres, Redis, RabbitMQ y la app
	$(COMPOSE) up -d --build

down: ## Para y elimina los contenedores (conserva volúmenes)
	$(COMPOSE) down

wait: ## Espera a que /actuator/health esté UP
	@set -a; [ -f .env ] && . ./.env; set +a; \
	url="http://localhost:$${TITAN_HTTP_PORT:-18080}/actuator/health"; \
	for attempt in $$(seq 1 60); do \
		if curl -fsS "$$url" 2>/dev/null | grep -q '"status":"UP"'; then \
			echo "TITAN health: UP ($$url)"; exit 0; \
		fi; \
		sleep 2; \
	done; \
	echo "TITAN no arrancó a tiempo. Estado de contenedores:"; \
	$(COMPOSE) ps; exit 1

logs: ## Sigue los logs de la app
	$(COMPOSE) logs -f app

ps: ## Estado de los servicios
	$(COMPOSE) ps

build: ## Construye la imagen Docker de la app
	docker build -t titan-order-platform:local .

test: ## Compila y ejecuta los tests JUnit dentro de Maven + JDK 21 (Docker)
	docker run --rm \
		-v "$(CURDIR)":/workspace \
		-v titan_m2:/root/.m2 \
		-w /workspace \
		$(MAVEN_IMAGE) \
		mvn -B -ntp test

test-local: ## Alternativa sin Docker, usando el JDK 21 local y el wrapper
	JAVA_HOME=$(JAVA21_HOME) ./mvnw -B -ntp test

it: ## verify + Testcontainers dentro de Maven/JDK 21 (socket Docker; Linux)
	docker run --rm --network host \
		-v "$(CURDIR)":/workspace \
		-v titan_m2:/root/.m2 \
		-v /var/run/docker.sock:/var/run/docker.sock \
		-e TESTCONTAINERS_HOST_OVERRIDE=127.0.0.1 \
		-w /workspace \
		$(MAVEN_IMAGE) \
		mvn -B -ntp verify

it-local: ## Alternativa con Testcontainers usando un JDK 21 completo local
	JAVA_HOME=$(JAVA21_HOME) ./mvnw -B -ntp verify

package: ## Empaqueta el jar dentro de Maven + JDK 21 (Docker)
	docker run --rm \
		-v "$(CURDIR)":/workspace \
		-v titan_m2:/root/.m2 \
		-w /workspace \
		$(MAVEN_IMAGE) \
		mvn -B -ntp -DskipTests package

smoke: ## Prueba el flujo end-to-end contra el stack levantado
	BASE_URL=$(BASE_URL) ./scripts/smoke.sh

clean: ## Baja el stack y borra los volúmenes de datos
	$(COMPOSE) down -v
