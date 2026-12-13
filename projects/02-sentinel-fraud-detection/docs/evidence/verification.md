# Evidencia de verificación — SENTINEL

Fecha de cierre: **2026-12-12**. Dataset sintético seed 42; artefacto `sentinel-xgb-a601f1ea4b85`.

Este directorio separa lo que **se ejecutó** de lo que solo está implementado o diseñado. Las cifras se copiaron de ejecuciones reales; no se estimaron métricas.

## Resumen

| Evidencia | Resultado | Detalle |
|---|---|---|
| Generación del dataset | 30.000 filas, 543 fraudes (1,81 %) | [model-and-data.md](model-and-data.md) |
| Entrenamiento | XGBoost 2.0.3, Python 3.11.18, split 70/15/15 | [model-and-data.md](model-and-data.md) |
| Suite pytest por defecto | **66 passed, 1 skipped, 219 warnings in 0.93s** | [tests.md](tests.md) |
| Integración Kafka con broker real | **1 passed, 221 warnings in 41.64s** | [kafka.md](kafka.md) |
| Ruff sobre `src` y `tests` | **All checks passed!** | [tests.md](tests.md) |
| `docker compose config --quiet` | **exit 0** | [tests.md](tests.md) |
| Smoke API con modelo real | `/health` ok, `/score` 200, fallback 503 | [api-smoke.md](api-smoke.md) |
| Stack completo API + consumer + producer | **No completado** por disco lleno | [kafka.md](kafka.md) |
| Cloud, drift, Kubernetes, carga | No incluido / no ejecutado | Este documento |

## Qué significa “hecho”

- **Ejecutado:** hay un comando, una salida y/o un artefacto verificable. Por ejemplo, el modelo incluido se cargó en la API y devolvió un score; el broker Kafka arrancó y el test de integración pasó.
- **Implementado, no ejecutado end-to-end:** el código existe y los tests unitarios pasan, pero no se completó el recorrido real. Es el caso del proceso `sentinel.kafka.consumer` consumiendo `transactions.raw` y publicando en `fraud.alerts` dentro del compose completo.
- **Diseñado / fuera de alcance:** autenticación, TLS, drift, monitoreo, feature store, cloud, exactly-once, multi-broker.

## Limitación de entorno

El disco del host quedó al 100 % durante la verificación. El build y los tests de la imagen de Python 3.11 sí se completaron; el reinicio de Kafka dentro del stack completo falló con `java.io.IOException: No space left on device`. No se ocultó esa falla: está reproducida en [kafka.md](kafka.md).

No quedaron contenedores de SENTINEL corriendo. Se ejecutó:

```bash
docker compose --profile tools down -v --remove-orphans
```

## Archivos de evidencia

- [tests.md](tests.md): suite, lint, compose config, comando y salida exacta.
- [model-and-data.md](model-and-data.md): dataset, hashes, splits, métricas, umbral y metadata.
- [api-smoke.md](api-smoke.md): smoke test de la API con el artefacto real y modo degradado.
- [kafka.md](kafka.md): broker KRaft, integración, fallo del stack completo y limpieza.

## No ejecutado

- No se ejecutó `make test` ni `make lint` directamente porque no había `.venv` local y el disco estaba crítico; se ejecutaron los comandos equivalentes dentro de la imagen `sentinel-fraud-test` (Python 3.11) con el código montado. Los targets del Makefile son los mismos comandos.
- No se ejecutó `make up` completo ni `make kafka-demo` / `make kafka-alerts`.
- No se midió cobertura porcentual, throughput, p95, carga, recuperación ante fallos, exactly-once ni drift.
- No se desplegó en nube ni Kubernetes. No se usaron datos reales.
