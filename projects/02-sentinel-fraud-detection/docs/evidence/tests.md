# Tests, lint y validación estática

## Entorno

- Imagen de test: `sentinel-fraud-test:latest`, construida con `Dockerfile` target `test`.
- Python **3.11.18**.
- Dependencias fijadas: xgboost 2.0.3, scikit-learn 1.9.1, pandas 3.1.2, numpy 2.4.6, pyarrow 26.0.1, fastapi 0.168.0, pydantic 2.14.4, pytest 9.2.0.
- Código final montado en `/work` para ejecutar exactamente los archivos del proyecto después del lint.

## Suite por defecto (sin Kafka)

```bash
cd projects/02-sentinel-fraud-detection
docker run --rm \
  -v "$PWD:/work" -w /work --user 1000:1000 \
  -e PYTHONPATH=/work/src \
  sentinel-fraud-test \
  python -m pytest -p no:cacheprovider
```

Salida real:

```text
66 passed, 1 skipped, 219 warnings in 0.93s
```

- **67 casos colectados**: 45 funciones de test; las parametrizaciones de validación de API y de umbral suman los casos restantes.
- El único skip es `tests/test_kafka_integration.py`, que exige `SENTINEL_KAFKA_INTEGRATION=1` y un broker.
- Los 219 warnings no son fallos:
  - 1 warning de deprecación de `TestClient` de Starlette/httpx.
  - 109 + 109 avisos internos de `kafka-python` por `importlib.resources.read_text`/`open_text`.

## Integración Kafka (opcional)

Con el broker levantado por separado:

```bash
docker run --rm --network host \
  -v "$PWD:/work" -w /work --user 1000:1000 \
  -e PYTHONPATH=/work/src \
  -e SENTINEL_KAFKA_INTEGRATION=1 \
  -e KAFKA_BOOTSTRAP_SERVERS=localhost:19092 \
  sentinel-fraud-test \
  python -m pytest -p no:cacheprovider -o addopts="" \
  -m kafka tests/test_kafka_integration.py -q
```

Salida real:

```text
1 passed, 221 warnings in 41.64s
```

La prueba crea tópicos únicos, produce dos transacciones, las procesa con un scorer stub, publica una alerta en `fraud.alerts`, la consume y borra los tópicos. **No ejecuta** el proceso `sentinel.kafka.consumer` completo. Ver [kafka.md](kafka.md).

## Lint

```bash
docker run --rm \
  -v "$PWD:/work" -w /work --user 1000:1000 \
  sentinel-fraud-test \
  python -m ruff check src tests --output-format concise
```

Salida real:

```text
All checks passed!
```

Ruff 0.15.2. Se corrigieron durante la verificación imports no usados, `zip()` sin `strict=`, alias de `datetime` y una variable muerta en `threshold.py`; después se volvió a ejecutar la suite con el resultado de 66 passed / 1 skipped.

## Docker Compose

```bash
docker compose config --quiet
```

Resultado: **exit 0** (sin salida). El compose incluye Kafka KRaft, API, consumer y el servicio de inicialización de permisos `kafka-init`.

## Makefile

Los targets son:

```text
make test  → python -m pytest
make lint  → python -m ruff check src tests
```

En este host no se invocaron `make test` ni `make lint` directamente porque no existía `.venv` local y el disco estaba al 100 %. Se ejecutaron los mismos comandos dentro de la imagen de test, que es el entorno fijado del proyecto. No se presenta como evidencia algo que no se haya ejecutado.

## No medido

- Cobertura porcentual: no se ejecutó `pytest-cov`; no se afirma un 80 %.
- Carga, throughput, p95/p99: no se ejecutó benchmark.
- Kafka exactly-once, multi-broker, caída de broker, DLQ: no probado.
- Cloud/Kubernetes/drift: fuera de alcance.
