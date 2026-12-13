SHELL := /usr/bin/env bash

PYTHON ?= python
ROWS ?= 24000
SEED ?= 42
INPUT ?= data/raw
WAREHOUSE ?= data/warehouse
IMAGE ?= aurora-lakehouse:local

.PHONY: help generate demo analytics test spark-test lint glue-bundle docker-build docker-test docker-demo clean

help:
	@echo "AURORA banking lakehouse"
	@echo "  make demo        generate 24k raw rows, run bronze/silver/gold and SQL"
	@echo "  make generate    regenerate raw CSV files only"
	@echo "  make analytics   run sql/*.sql against an existing warehouse"
	@echo "  make test        pytest (unit + local Spark)"
	@echo "  make lint        compileall + ruff + bash syntax + terraform fmt if present"
	@echo "  make glue-bundle build dist/aurora-glue.zip for AWS Glue --extra-py-files"
	@echo "  make docker-build / docker-test / docker-demo"
	@echo "  make clean       delete local warehouse artifacts"

generate:
	$(PYTHON) -m aurora.pipeline --stage generate --input $(INPUT) --rows $(ROWS) --seed $(SEED) --regenerate

demo:
	$(PYTHON) -m aurora.pipeline --stage all --input $(INPUT) --warehouse $(WAREHOUSE) \
		--rows $(ROWS) --seed $(SEED) --regenerate --clean

analytics:
	$(PYTHON) -m aurora.pipeline --stage sql --warehouse $(WAREHOUSE)

test:
	$(PYTHON) -m pytest -q

spark-test:
	$(PYTHON) -m pytest -q tests/test_transforms_spark.py tests/test_pipeline_spark.py

lint:
	bash scripts/lint.sh

glue-bundle:
	$(PYTHON) scripts/package_glue.py

docker-build:
	docker build -t $(IMAGE) .

docker-test:
	docker run --rm $(IMAGE) make test

docker-demo:
	docker run --rm $(IMAGE) make demo

clean:
	rm -rf $(WAREHOUSE) dist
