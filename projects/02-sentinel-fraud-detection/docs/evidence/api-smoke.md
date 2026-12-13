# Smoke test de la API con el modelo real

Fecha: 2026-12-12. Imagen: `sentinel-fraud-api:local` (Dockerfile target `runtime`, Python 3.11). Modelo montado desde `models/`; puerto host **18000**.

## Arranque

```bash
docker run -d --rm --name sentinel-api-smoke \
  -p 18000:8000 \
  -v "$PWD/models:/app/models:ro" \
  sentinel-fraud-api:local
```

La API estuvo lista en 3 s. El contenedor se detuvo al final y no quedó corriendo.

## GET /health

```json
{"status":"ok","model_loaded":true,"model_version":"sentinel-xgb-a601f1ea4b85","threshold":0.6341115236282349,"detail":null}
```

## GET /model

Se consultaron los campos principales y las métricas de test:

```json
{
  "model_version": "sentinel-xgb-a601f1ea4b85",
  "trained_at": "2026-12-12T23:48:25+00:00",
  "threshold": 0.6341115236282349,
  "feature_count": 34
}
```

Métricas de test devueltas:

```json
{
  "alert_count": 288,
  "alert_rate": 0.064,
  "brier": 0.055342,
  "confusion": {"fn": 26, "fp": 230, "tn": 4186, "tp": 58},
  "cost_per_transaction_usd": 2.183013,
  "expected_cost_usd": 9823.56,
  "f1": 0.311828,
  "fraud_count": 84,
  "pr_auc": 0.383009,
  "precision": 0.201389,
  "precision_lift": 10.7887,
  "prevalence": 0.018667,
  "recall": 0.690476,
  "roc_auc": 0.932459,
  "threshold": 0.634112,
  "transaction_count": 4500
}
```

## POST /score — transacción de alto riesgo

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

Respuesta real (HTTP 200):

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

`latency_ms` es el tiempo interno de esa petición en esta máquina. Es **una muestra**, no un benchmark ni un p95.

## Validación — timestamp sin timezone

Se envía el mismo payload con `"event_time": "2025-12-01T02:15:00"`. Respuesta real: **HTTP 422**.

```json
{"detail":[{"type":"value_error","loc":["body","event_time"],"msg":"Value error, event_time must include a timezone offset","input":"2025-12-01T02:15:00","ctx":{"error":{}}}]}
```

## Modo degradado sin modelo

Se levantó otro contenedor en el puerto 18001 con un directorio vacío montado en `/app/models`.

```bash
docker run -d --rm --name sentinel-api-degraded \
  -p 18001:8000 \
  -v "/tmp/opencode/empty-models:/app/models:ro" \
  sentinel-fraud-api:local
```

`GET /health` (HTTP 200):

```json
{"status":"degraded","model_loaded":false,"model_version":null,"threshold":null,"detail":"model metadata not found at /app/models/model_metadata.json; run 'make train' first"}
```

`POST /score` (HTTP 503):

```json
{"detail":{"code":"model_not_loaded","message":"No model artifact loaded. Run 'make train' and restart the API."}}
```

La API no inventa scores ni falla al arrancar; queda degradada y lo informa.

## Cobertura de la API en la suite

El smoke anterior valida el camino real con el artefacto. La suite pytest, con un scorer stub, cubre además:

- `/score/batch` con resumen de alertas y tasa.
- Rechazo de lotes vacíos, lote > 500 y límite runtime (`413`).
- Campos extra, strings numéricos, booleanos en campos numéricos, países/canales/categorías inválidos, importes fuera de rango, timezone ausente e IDs inválidos (`422`).
- `/model` sin modelo (`503`) y `/health` degradado (`200`).

No se ejecutó un smoke de `/score/batch` con el modelo real; esa parte está cubierta con stub en los tests y no se presenta como medición de producción.

## Limpieza

```bash
docker stop sentinel-api-smoke sentinel-api-degraded
```

Ambos contenedores se eliminaron (`--rm`). No quedaron contenedores de SENTINEL corriendo.
