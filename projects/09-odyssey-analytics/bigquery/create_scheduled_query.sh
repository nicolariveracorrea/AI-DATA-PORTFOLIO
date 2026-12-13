#!/usr/bin/env bash
# Crea la scheduled query diaria de ODYSSEY en BigQuery.
# NO EJECUTADO en este repositorio: requiere proyecto GCP, bq autenticado y la
# tabla odyssey_marts.kpi_diario ya creada.
#
# Uso:
#   GCP_PROJECT_ID=mi-proyecto ./bigquery/create_scheduled_query.sh
set -euo pipefail

: "${GCP_PROJECT_ID:?Define GCP_PROJECT_ID antes de ejecutar}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

bq --project_id="${GCP_PROJECT_ID}" query \
  --use_legacy_sql=false \
  --location=US \
  --display_name="odyssey-daily-kpi" \
  --schedule="every day 05:00" \
  --target_dataset=odyssey_marts \
  --maximum_bytes_billed=1073741824 \
  < "${SCRIPT_DIR}/scheduled_query_daily_kpi.sql"

echo "Scheduled query 'odyssey-daily-kpi' creada en ${GCP_PROJECT_ID} (verificar en la consola)."
