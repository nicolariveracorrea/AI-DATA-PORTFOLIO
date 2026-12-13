# SENTINEL — detección de fraude transaccional con XGBoost, FastAPI y Kafka

Proyecto de portafolio que implementa el ciclo completo de un sistema de scoring de fraude: generación reproducible de transacciones sintéticas, ingeniería de features, entrenamiento XGBoost con clases desbalanceadas y split temporal, elección de umbral por costo, API FastAPI y camino de streaming con Kafka.

> **Alcance honesto:** los datos son 100 % sintéticos. No hay conexión a un core bancario, proveedor de pagos, nube ni datos reales. La API y el artefacto de modelo fueron ejecutados y probados; el broker Kafka KRaft arrancó y la prueba de integración de transporte pasó. El stack completo API + consumer + producer **no se completó en este host** por falta de espacio en disco. Los detalles y la diferencia entre “ejecutado” y “diseñado” están en [docs/evidence/verification.md](docs/evidence/verification.md).

## Estado de ejecución

| Pieza | Estado real | Evidencia |
|---|---|---|
| Dataset sintético CSV + Parquet | **Ejecutado** | [data/dataset_manifest.json](data/dataset_manifest.json) |
| Entrenamiento XGBoost y artefacto | **Ejecutado** en Docker Python 3.11 | [models/model_metadata.json](models/model_metadata.json) |
| Tests unitarios/API/modelo | **66 passed, 1 skipped** | [docs/evidence/tests.md](docs/evidence/tests.md) |
| Test de integración Kafka | **1 passed** con broker real | [docs/evidence/kafka.md](docs/evidence/kafka.md) |
| Smoke test de la API con el modelo real | **Ejecutado** | [docs/evidence/api-smoke.md](docs/evidence/api-smoke.md) |
| Ruff | **All checks passed** | [docs/evidence/tests.md](docs/evidence/tests.md) |
| `docker compose config` | **Válido** (exit 0) | [docs/evidence/tests.md](docs/evidence/tests.md) |
| Stack completo Kafka + API + consumer + producer | **No completado**: Kafka no pudo reiniciar sin disco | [docs/evidence/kafka.md](docs/evidence/kafka.md) |
| Nube, drift, monitoreo, Kubernetes | **No incluido** | [Límites](#límites-y-siguientes-pasos) |

No se hicieron commits desde el agente. No quedaron contenedores de SENTINEL corriendo al cierre.

## Arquitectura

```text
                    ┌─────────────────────────────────────────────┐
                    │  Generador sintético (seed 42)              │
                    │  latente de fraude + bursts + velocity      │
                    └───────────────┬─────────────────────────────┘
                                    │
                     data/transactions.csv / .parquet
                                    │
                    ┌───────────────▼─────────────────────────────┐
                    │  FeatureBuilder (34 columnas)               │
                    │  numéricas + one-hot con vocabulario train  │
                    └───────────────┬─────────────────────────────┘
                                    │
                    ┌───────────────▼─────────────────────────────┐
                    │  Split temporal 70/15/15                    │
                    │  XGBoost + scale_pos_weight                 │
                    │  umbral por coste en validación             │
                    └───────────────┬─────────────────────────────┘
                                    │
                  models/sentinel_fraud.json + model_metadata.json
                       │                              │
        ┌──────────────▼──────────────┐   ┌───────────▼────────────────────┐
        │ FastAPI                     │   │ Kafka consumer                  │
        │ /health /model              │   │ transactions.raw                │
        │ /score /score/batch         │   │ → scoring por micro-batches     │
        │ fallback 503 si no modelo   │   │ → fraud.alerts si ≥ umbral      │
        └─────────────────────────────┘   └───────────┬────────────────────┘
                                                      │
                                              fraud.alerts
```

El scoring online y el consumidor comparten `FeatureBuilder`, el artefacto y el umbral. Esto reduce el riesgo de *training-serving skew*. La API no depende de Kafka: arranca sin broker y sin modelo (en modo degradado).

## Datos sintéticos

- **30.000 transacciones**, **1.500 clientes sintéticos**, seed **42**.
- Tasa objetivo de fraude **1,8 %**; resultado: **543 fraudes / 30.000 = 1,81 %**.
- Rango temporal: `2025-01-01T00:03:59Z` a `2025-12-31T23:51:54Z`.
- 30 % de las autorizaciones son *follow-ups* dentro de 3 horas de otra transacción del mismo cliente; esto hace que `velocity_24h` no sea una columna casi constante. La velocidad se calcula **solo con transacciones anteriores** en una ventana móvil de 24 h.
- Variables crudas: importe, hora UTC, día de semana, canal, país, categoría de comercio, velocidad 24 h, riesgo de dispositivo y cruce de frontera.
- La etiqueta se genera con un modelo logístico latente sobre esas señales (importe, horario nocturno, canal, categoría, dispositivo, velocidad y cruce de frontera) más ruido. No se usan identificadores ni información futura.
- Los países no tienen una propensión de fraude fija: el país es una categoría y el cruce de frontera es una señal independiente. Es un dataset didáctico, no una muestra representativa de poblaciones reales.

Archivos generados:

| Archivo | Tamaño | SHA-256 |
|---|---:|---|
| `data/transactions.csv` | 2.672.298 bytes | `7214d8632fc210d322cf3fbcc147a4cf4cb93e3cb96f7c6887b4866e1b9c2e4b` |
| `data/transactions.parquet` | 800.344 bytes | `a34ccc654e8e587264acbe0c81f879841c12a6cd40bde23e2c304bf7d351f96d` |
| `data/dataset_manifest.json` | 586 bytes | incluye conteos, fechas y hashes |

Regeneración con el generador:

```bash
PYTHONPATH=src python -m sentinel.generate \
  --rows 30000 --seed 42 --target-fraud-rate 0.018 --output-dir data
```

O con Docker, sin instalar Python local:

```bash
docker build --target runtime -t sentinel-fraud-api:local .
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD/data:/app/data" sentinel-fraud-api:local \
  python -m sentinel.generate --rows 30000 --seed 42 --target-fraud-rate 0.018 --output-dir /app/data
```

`make data` solo genera si faltan los archivos; para forzar una regeneración hay que borrar `data/transactions.csv` y `data/transactions.parquet` o ejecutar el comando anterior.

## Features y prevención de leakage

El contrato tiene **34 columnas** de modelo:

- 9 numéricas: `amount`, `hour`, `day_of_week`, `velocity_24h`, `device_risk`, `is_cross_border`, `log_amount`, `amount_per_velocity`, `is_night`.
- 25 one-hot: 5 canales + 10 países + 10 categorías de comercio, con vocabulario fijado en train.

Controles aplicados:

1. **Velocidad causal:** `velocity_24h` cuenta únicamente eventos anteriores del mismo cliente dentro de las 24 h previas; el evento actual no se cuenta. La función está probada con un caso de frontera exacto a 24 h.
2. **Sin identificadores:** `transaction_id`, `customer_id` y `event_time` no son features. `hour` y `day_of_week` se derivan del timestamp.
3. **Split cronológico 70/15/15:** train termina antes de que empiece validación; validación termina antes de test. No hay transacciones del mismo timestamp repartidas entre splits.
4. **Vocabulario solo de train:** categorías no vistas en entrenamiento se convierten en un bloque one-hot de ceros; no se aprende de validación ni de test.
5. **Sin target encoding ni agregados que usen la etiqueta.**
6. **Umbral elegido en validación:** test se usa una sola vez para reportar métricas, no para elegir el umbral.

Limitación: en la API, `velocity_24h` llega en el request. En producción debería calcularse en el servidor o en un feature store con semántica de event time; confiar en el cliente permite manipular esa señal. Está documentado como límite.

## Modelo y desbalance

Entrenamiento ejecutado en Docker con Python **3.11.18**, XGBoost **2.0.3**, scikit-learn **1.9.1**, pandas **3.1.2**, NumPy **2.4.6**.

Parámetros principales:

| Parámetro | Valor |
|---|---:|
| `objective` | `binary:logistic` |
| `eval_metric` | `aucpr` |
| `num_boost_round` | 350 |
| `max_depth` | 4 |
| `eta` | 0.05 |
| `subsample` | 0.8 |
| `colsample_bytree` | 0.8 |
| `min_child_weight` | 2 |
| `tree_method` | `hist` |
| `scale_pos_weight` | 53.123711 |
| seed | 42 |

`scale_pos_weight = negativos_train / positivos_train = 20.612 / 388 = 53,1237`. No se usa accuracy como métrica principal porque con 1,8 % de positivos sería engañosa; se reportan ROC-AUC, PR-AUC, precision, recall, F1, matriz de confusión y costo.

### Splits

| Split | Filas | Fraudes | Tasa | Inicio | Fin |
|---|---:|---:|---:|---|---|
| Train | 21.000 | 388 | 1,85 % | 2025-01-01 | 2025-09-13 |
| Validación | 4.500 | 71 | 1,58 % | 2025-09-13 | 2025-11-06 |
| Test | 4.500 | 84 | 1,87 % | 2025-11-06 | 2025-12-31 |

### Métricas de test (artefacto incluido)

| Métrica | Umbral por costo `0.634112` | Umbral por defecto `0.5` |
|---|---:|---:|
| ROC-AUC | 0.932459 | 0.932459 |
| PR-AUC | 0.383009 | 0.383009 |
| Precision | 0.201389 | 0.160950 |
| Recall | 0.690476 | 0.726190 |
| F1 | 0.311828 | 0.263499 |
| Alertas / 4.500 | 288 (6,40 %) | 379 (8,42 %) |
| TP / FP / TN / FN | 58 / 230 / 4.186 / 26 | 61 / 318 / 4.098 / 23 |
| Costo esperado | USD 9.823,56 | USD 10.149,16 |

La precision tiene un lift de **10,79×** sobre la prevalencia de test (1,87 %). El Brier score es 0.055342; el modelo **no está calibrado** y los scores se usan para ordenar y aplicar el umbral, no como probabilidad de negocio.

El artefacto y su metadata están en:

- `models/sentinel_fraud.json` — 649.868 bytes, SHA-256 `a601f1ea4b85912832d09aa24020e0faaee84029e5f30d6ef3d55f46bbfedf5b`.
- `models/model_metadata.json` — 7.130 bytes, `model_version = sentinel-xgb-a601f1ea4b85`.
- Metadata incluye splits, features, umbrales, métricas, costo, importancia de variables, versiones y hashes.

Las cinco variables con mayor ganancia en el artefacto fueron `channel__pos`, `is_night`, `log_amount`, `amount`, `merchant_category__gift_cards` (detalle completo en la metadata).

## Umbral y coste

El umbral de decisión se elige en **validación**, no en test, minimizando el costo esperado:

- Falso positivo: **USD 15** de revisión manual.
- Falso negativo: importe de la transacción, **capado a USD 5.000** para que una sola operación extrema no domine la decisión.
- Predicción positiva: `fraud_probability >= threshold`.
- Se recorren todos los umbrales candidatos en O(n log n), agrupando scores empatados.

Resultados del tuning en validación:

| Criterio | Umbral | Métrica |
|---|---:|---:|
| Costo mínimo (elegido) | **0.634112** | costo USD 10.241,03 |
| F1 máximo (referencia) | 0.886153 | F1 0.290909 |
| Default | 0.500000 | — |

En test, el umbral elegido ahorra **USD 325,60 (3,21 %)** frente a 0,5 y genera **91 alertas menos**. La diferencia es modesta porque el umbral de costo y el de 0,5 están relativamente cerca en este dataset; el valor del ejercicio es el procedimiento explícito, no maquillar la ganancia.

El costo es una elección de negocio. Si cambia el costo de revisión, la capacidad del equipo o el cap del importe, el umbral debe recalcularse. No hay restricción de capacidad de alertas en esta versión.

## API

La API usa FastAPI + Pydantic v2 y carga el artefacto al arrancar. Si el artefacto no existe, `/health` responde `200` con `status="degraded"` y los endpoints de scoring responden `503` con un error claro; nunca inventa scores.

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/health` | Estado del proceso y del modelo |
| GET | `/model` | Versión, umbral, features y métricas |
| POST | `/score` | Scoring de una transacción |
| POST | `/score/batch` | Scoring de 1 a 500 transacciones |

Validación estricta:

- `extra="forbid"`: campos desconocidos producen `422`.
- `event_time` debe incluir timezone; se normaliza a UTC.
- `amount` finito, `> 0` y `<= 1.000.000`; se rechazan strings y booleanos.
- `device_risk` en `[0, 1]`; `velocity_24h` entero no negativo.
- `channel`, `country` y `merchant_category` usan literales cerrados.
- Batch máximo 500 por defecto (`SENTINEL_MAX_BATCH_SIZE`); un lote mayor devuelve `413` si el límite runtime es menor, o `422` si supera el máximo del contrato.

Ejemplo real ejecutado contra el modelo incluido:

```bash
curl -s -X POST http://127.0.0.1:18000/score \
  -H 'Content-Type: application/json' \
  -d '{
    "transaction_id": "TX-00012345",
    "customer_id": "CUST-00123",
    "event_time": "2025-12-01T02:15:00Z",
    "amount": 899.99,
    "channel": "web",
    "country": "US",
    "merchant_category": "electronics",
    "velocity_24h": 4,
    "device_risk": 0.82,
    "is_cross_border": true
  }'
```

Respuesta real:

```json
{
  "transaction_id": "TX-00012345",
  "fraud_probability": 0.9677091240882874,
  "is_fraud": true,
  "threshold": 0.6341115236282349,
  "risk_level": "high",
  "model_version": "sentinel-xgb-a601f1ea4b85",
  "latency_ms": 7.307
}
```

La latencia de 7,307 ms es **una muestra local** del servidor para una transacción, no un benchmark. El endpoint batch construye una sola matriz y llama al booster una vez; no se midió p95 ni throughput bajo carga.

Respuesta sin timezone (rechazada con 422):

```json
{
  "detail": [
    {
      "type": "value_error",
      "loc": ["body", "event_time"],
      "msg": "Value error, event_time must include a timezone offset",
      "input": "2025-12-01T02:15:00"
    }
  ]
}
```

Modo degradado sin modelo:

```text
GET /health  → 200 {"status":"degraded","model_loaded":false,
                    "detail":"model metadata not found at /app/models/model_metadata.json; run 'make train' first"}
POST /score  → 503 {"detail":{"code":"model_not_loaded",
                    "message":"No model artifact loaded. Run 'make train' and restart the API."}}
```

La API no tiene autenticación, TLS ni rate limiting; está pensada para demo local. No se expone como servicio público.

## Kafka

Diseño:

- Kafka **KRaft 3.9.1**, sin ZooKeeper, un solo broker.
- Tópicos: `transactions.raw` y `fraud.alerts`.
- Puertos no estándar: host **19092** → broker externo; API host **18000**.
- Productor de demo: muestrea transacciones del dataset, **omite `is_fraud`** (la etiqueta no viaja al scorer).
- Consumidor: micro-batches (`max_poll_records=100`), scoring en lote, publica alertas solo si `score >= threshold`, hace `flush` del productor y luego `commit` de offsets. Es **at-least-once**; un fallo puede duplicar una alerta.
- No hay deduplicación persistente ni DLQ. Un payload inválido se cuenta, se registra y se commitea para no bloquear la partición; no se reintenta indefinidamente.
- `transaction_id` se usa como clave de partición/orden, no como garantía de exactly-once.

```bash
make up          # Kafka + API + consumer
make kafka-demo  # 25 transacciones fraudulentas conocidas
make kafka-alerts
make down
```

La imagen de Kafka se ejecuta como `appuser` (UID 1000). El servicio `kafka-init` ajusta la propiedad del volumen antes de arrancar el broker; sin ese paso el arranque falla con `AccessDeniedException` sobre `/tmp/kraft-combined-logs`.

### Lo que sí se ejecutó

1. `docker compose up -d kafka` tras el ajuste de permisos: broker **healthy** (intento 5).
2. Prueba de integración con broker real: **1 passed** en 41,64 s. Crea tópicos únicos, produce dos transacciones, las puntúa con un scorer stub, publica una alerta y la consume; luego borra los tópicos. No usa el proceso `sentinel.kafka.consumer` completo.

### Lo que no se completó

`docker compose up -d api consumer` levantó la API healthy, pero al recrear Kafka el broker murió con:

```text
java.io.IOException: No space left on device
...
ERROR Encountered fatal fault: caught exception
```

El consumer no arrancó (`condition "service_healthy" of service "kafka" not met`). Por tanto **no se ejecutó** el demo end-to-end producer → consumer → `fraud.alerts` en este host. El código y el compose existen, pero no se presentan como probados end-to-end. Después se ejecutó `docker compose --profile tools down -v --remove-orphans`; no quedaron contenedores de SENTINEL.

Comandos previstos cuando haya disco suficiente:

```bash
make up
make kafka-demo
make kafka-alerts
make down
```

## Cómo ejecutar

### Local (Python 3.11+)

```bash
cd projects/02-sentinel-fraud-detection
make install     # crea .venv e instala requirements-dev.txt
make data        # genera CSV + Parquet si faltan
make train       # entrena, elige umbral y escribe models/
make test        # pytest, sin Kafka
make lint        # ruff
make serve       # API en 127.0.0.1:8000
```

`make train` usa por defecto 30.000 filas, seed 42 y costo de revisión USD 15. El threshold y todas las métricas quedan en `models/model_metadata.json`.

### Docker

```bash
make docker-test   # build target test + pytest en Python 3.11
make docker-train  # entrena dentro de la imagen runtime
make up            # Kafka + API + consumer (requiere disco)
make down          # baja todo y borra el volumen de Kafka
```

Dockerfile multi-stage:

- `test`: dependencias de test + pytest.
- `runtime`: API/consumer, usuario no-root UID 1000, healthcheck.
- Base `python:3.11-slim`; dependencias fijadas en `requirements.txt` y `requirements-dev.txt`.

La imagen runtime pesa ~1,69 GB y la de test ~1,75 GB en este host. El build necesita espacio libre; el entorno de verificación se quedó sin disco y por eso no se completó el stack entero.

### Variables de entorno

Ver `.env.example`. Las principales:

| Variable | Default |
|---|---|
| `SENTINEL_MODEL_DIR` | `./models` |
| `SENTINEL_DATA_PATH` | `./data/transactions.csv` |
| `SENTINEL_API_PORT` | `18000` (compose) |
| `KAFKA_HOST_PORT` | `19092` |
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:19092` |
| `KAFKA_TRANSACTION_TOPIC` | `transactions.raw` |
| `KAFKA_ALERT_TOPIC` | `fraud.alerts` |
| `KAFKA_CONSUMER_GROUP` | `sentinel-scorer` |
| `SENTINEL_MAX_BATCH_SIZE` | `500` |

No se requieren secretos. No hay archivo `.env` incluido.

## Tests y calidad

Resultado real en la imagen Docker Python 3.11 con dependencias fijadas:

```text
66 passed, 1 skipped, 219 warnings in 0.93s
```

- **67 casos colectados** (45 funciones; las parametrizaciones de validación de API y umbral suman casos).
- **1 skipped** por defecto: `tests/test_kafka_integration.py`, que solo corre con `SENTINEL_KAFKA_INTEGRATION=1` y un broker.
- Con broker real: `1 passed, 221 warnings in 41.64s`.
- Warnings: deprecación de `TestClient` de Starlette/httpx y 218 avisos internos de `kafka-python` sobre `importlib.resources`; no son fallos.
- No se midió cobertura porcentual; no se afirma 80 %.
- `ruff 0.15.2` sobre `src` y `tests`: `All checks passed!`.
- `docker compose config --quiet`: exit 0.
- `make test` y `make lint` no se invocaron directamente en este host porque no había `.venv` local y el disco estaba al límite; se ejecutaron los comandos equivalentes dentro de la imagen de test. Ver [tests.md](docs/evidence/tests.md).

Cobertura funcional de la suite:

- Generación reproducible, contrato de columnas, hashes, bursts y velocidad causal.
- Features derivadas, one-hot, categorías no vistas, round-trip de configuración y ausencia de columnas prohibidas.
- Umbral por costo, F1, empates, cap de importe, casos extremos y errores de validación.
- API con scorer stub: health, model, score, batch, límites, 422 y modo degradado.
- Artefacto real: entrenamiento pequeño, guardado, checksum, carga, scoring e info.
- Pipeline Kafka puro: decode, validación, alertas y micro-batches.
- Integración Kafka opcional: broker real.

## Límites y siguientes pasos

- Datos sintéticos y patrones diseñados; no hay validación con fraude real ni con poblaciones reales.
- Sin calibración de probabilidades (isotonic/Platt). El umbral compensa el ranking, pero los valores no son probabilidades de negocio.
- Sin monitoreo de drift, performance del modelo en producción, feature store ni lineage.
- La API confía en `velocity_24h` provisto por el cliente; en producción debe calcularse server-side.
- Sin autenticación, TLS, CORS, rate limiting ni protección de secrets; solo demo local.
- Kafka de un solo broker, sin Schema Registry, sin exactly-once, sin DLQ ni deduplicación persistente.
- No hay benchmark de latencia/throughput ni prueba de carga; la latencia reportada es una muestra.
- El stack completo API + consumer + producer no se completó por disco; queda como verificación pendiente.
- Próximos pasos razonables: feature store con ventanas event-time, calibración, umbral con restricción de capacidad, drift monitoring, DLQ, deduplicación por `transaction_id`, tests de carga y despliegue con auth/TLS.

## Estructura

```text
02-sentinel-fraud-detection/
├── src/sentinel/
│   ├── api/
│   │   ├── main.py           # FastAPI, carga del modelo, fallback
│   │   └── schemas.py        # Pydantic estricto
│   ├── kafka/
│   │   ├── consumer.py       # consumo + scoring + alertas
│   │   ├── pipeline.py       # decode/scoring puro, testeable
│   │   └── producer.py       # productor de demo
│   ├── config.py
│   ├── features.py           # FeatureBuilder compartido
│   ├── generate.py           # dataset sintético seeded
│   ├── metrics.py
│   ├── model.py              # carga, checksum, predicción
│   ├── schema.py
│   ├── scoring.py
│   ├── threshold.py
│   └── train.py
├── tests/                    # 67 casos (66 activos + 1 integración opcional)
├── data/                     # CSV, Parquet y manifest
├── models/                   # XGBoost JSON + metadata
├── docs/evidence/            # evidencia exacta de ejecución
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
└── .env.example
```

## Checklist de evidencia

- [x] Dataset sintético reproducible con seed, CSV/Parquet y hashes.
- [x] Features sin identificadores ni target; vocabulario solo de train.
- [x] Velocidad causal y prueba de frontera de 24 h.
- [x] Split temporal 70/15/15 sin solapamiento.
- [x] Desbalance tratado con `scale_pos_weight` y métricas PR/ROC/confusión.
- [x] Umbral por costo elegido en validación y comparado con 0,5.
- [x] Modelo XGBoost y metadata JSON con hashes.
- [x] API con `/health`, `/model`, `/score`, `/score/batch`, validación estricta y fallback 503.
- [x] Kafka producer/consumer y compose KRaft sin ZooKeeper.
- [x] Tests de generación, features, umbral, API, artefacto y pipeline Kafka.
- [x] Test de integración Kafka opcional ejecutado contra broker real.
- [x] Evidencia de tests, modelo, API y Kafka en `docs/evidence/`.
- [ ] Stack completo API + consumer + producer ejecutado end-to-end (bloqueado por disco).
- [ ] Autenticación/TLS, drift, carga, cloud y operación real.

## Evidencia

- [Verificación y estado](docs/evidence/verification.md)
- [Tests y lint](docs/evidence/tests.md)
- [Datos y modelo](docs/evidence/model-and-data.md)
- [Smoke test de API](docs/evidence/api-smoke.md)
- [Kafka: broker, integración y bloqueo](docs/evidence/kafka.md)
- [Dataset manifest](data/dataset_manifest.json)
- [Metadata del modelo](models/model_metadata.json)

## Licencia

MIT, según la licencia del portafolio: [LICENSE](../../LICENSE).
