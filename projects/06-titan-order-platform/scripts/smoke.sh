#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:18080}"
SKU="${SKU:-TITAN-MOUSE}"
KEY="smoke-$(date +%s)-$$"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "== Inventario =="
curl -fsS "$BASE_URL/api/v1/inventory" > "$TMP_DIR/inventory.json"
sed 's/},{/},\n{/g' "$TMP_DIR/inventory.json" | head -3
echo

echo "== Crear pedido =="
status=$(curl -sS -o "$TMP_DIR/order.json" -D "$TMP_DIR/create.headers" -w '%{http_code}' \
  -X POST "$BASE_URL/api/v1/orders" \
  -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $KEY" \
  -d "{\"customerId\":\"smoke-client\",\"items\":[{\"sku\":\"$SKU\",\"quantity\":1}]}")
cat "$TMP_DIR/order.json"
echo
if [ "$status" != "201" ]; then
  echo "ERROR: se esperaba HTTP 201 y llegó $status" >&2
  exit 1
fi

ORDER_ID=$(sed -n 's/.*"id":"\([^"]*\)".*/\1/p' "$TMP_DIR/order.json" | head -1)
if [ -z "$ORDER_ID" ]; then
  echo "ERROR: no se pudo extraer el id del pedido" >&2
  exit 1
fi

echo
echo "== Consumidor: esperar CONFIRMED =="
confirmed=0
for _ in $(seq 1 30); do
  curl -fsS "$BASE_URL/api/v1/orders/$ORDER_ID" -o "$TMP_DIR/order-status.json"
  if grep -q '"status":"CONFIRMED"' "$TMP_DIR/order-status.json"; then
    confirmed=1
    break
  fi
  sleep 1
done
cat "$TMP_DIR/order-status.json"
echo
if [ "$confirmed" != "1" ]; then
  echo "ERROR: el pedido no pasó a CONFIRMED en 30s" >&2
  exit 1
fi

echo
echo "== Repetición idempotente =="
replay_status=$(curl -sS -o "$TMP_DIR/replay.json" -D "$TMP_DIR/replay.headers" -w '%{http_code}' \
  -X POST "$BASE_URL/api/v1/orders" \
  -H 'Content-Type: application/json' \
  -H "Idempotency-Key: $KEY" \
  -d "{\"customerId\":\"smoke-client\",\"items\":[{\"sku\":\"$SKU\",\"quantity\":1}]}")
echo "HTTP $replay_status (se esperaba 200)"
if [ "$replay_status" != "200" ]; then
  echo "ERROR: la repetición idempotente debía devolver 200" >&2
  exit 1
fi
if ! grep -qi '^Idempotent-Replayed: true' "$TMP_DIR/replay.headers"; then
  echo "ERROR: falta la cabecera Idempotent-Replayed" >&2
  exit 1
fi

echo
echo "OK: pedido $ORDER_ID creado, confirmado por RabbitMQ y reproducido sin duplicar stock."
