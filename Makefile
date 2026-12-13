SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help

PROJECTS := $(sort $(notdir $(wildcard projects/*)))

.PHONY: help list verify test-all clean

help:
	@echo "AI & Data Portfolio"
	@echo ""
	@echo "  make list       Proyectos y rutas"
	@echo "  make verify     Validacion estatica (bash/python/json/links)"
	@echo "  make test-all   make test en cada proyecto (requiere Docker)"
	@echo "  make clean      Limpia caches locales"
	@echo ""
	@echo "Proyectos:"
	@for p in $(PROJECTS); do printf "  - %s\n" "$$p"; done

list:
	@for p in $(PROJECTS); do printf "%-40s %s\n" "$$p" "projects/$$p/README.md"; done

verify:
	@bash scripts/verify_all.sh

test-all:
	@set -e; for p in $(PROJECTS); do \
		if [ -f "projects/$$p/Makefile" ]; then \
			echo "== $$p =="; $(MAKE) -C "projects/$$p" test; \
		else \
			echo "== $$p (sin Makefile, omitido) =="; \
		fi; \
	done

clean:
	@find . -type d -name __pycache__ -prune -exec rm -rf {} +
	@find . -type d -name .pytest_cache -prune -exec rm -rf {} +
	@find . -type d -name target -prune -exec rm -rf {} +
	@echo "clean ok"
