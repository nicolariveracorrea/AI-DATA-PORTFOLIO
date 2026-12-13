#!/usr/bin/env bash
# Smoke test HTTP de la API. Uso: scripts/smoke_api.sh [base_url]
# ORION_API_TOKEN opcional. No imprime tokens ni datos sensibles.
set -euo pipefail

BASE_URL="${1:-http://127.0.0.1:8100}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AUTH=()
if [[ -n "${ORION_API_TOKEN:-}" ]]; then
  AUTH=(-H "Authorization: Bearer ${ORION_API_TOKEN}")
fi

echo "== GET ${BASE_URL}/ready"
curl -fsS "${BASE_URL}/ready"
echo

echo "== GET ${BASE_URL}/model"
curl -fsS "${AUTH[@]}" "${BASE_URL}/model"
echo

echo "== POST ${BASE_URL}/predict"
curl -fsS -X POST "${BASE_URL}/predict" \
  "${AUTH[@]}" \
  -H "Content-Type: application/json" \
  --data @"${SCRIPT_DIR}/predict_example.json"
echo
