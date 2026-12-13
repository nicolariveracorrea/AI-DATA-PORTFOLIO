#!/usr/bin/env bash
# Genera datos sintéticos de demostración para CHRONOS.
#
# No borra archivos existentes: crea/actualiza los jobs, fuentes y elementos
# de cola usados por config/etl_jobs.json. Los timestamps son relativos a now.
set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
readonly RUNTIME="${ROOT_DIR}/runtime"

for command in date mkdir touch; do
  command -v "${command}" >/dev/null 2>&1 || {
    printf 'ERROR: falta %s\n' "${command}" >&2
    exit 1
  }
done

NOW="$(date +%s)"
mkdir -p "${RUNTIME}/jobs" "${RUNTIME}/sources" \
  "${RUNTIME}/queue/orders_pending" "${RUNTIME}/queue/billing_pending"

write_job_state() {
  local name="$1" status="$2" last_success="$3" last_run="$4"
  local duration="$5" rows="$6" total="$7" failures="$8"
  cat >"${RUNTIME}/jobs/${name}.json" <<EOF
{
  "job": "${name}",
  "status": "${status}",
  "last_success_timestamp": ${last_success},
  "last_run_timestamp": ${last_run},
  "duration_seconds": ${duration},
  "rows_processed": ${rows},
  "rows_processed_total": ${total},
  "failures_total": ${failures}
}
EOF
}

# orders_cdc: sano. Último éxito hace 8 minutos, SLA 30 minutos.
write_job_state "orders_cdc" "success" $((NOW - 480)) $((NOW - 470)) \
  42.5 12450 5340000 0
printf 'order_id,customer_id,amount,created_at\n1001,C-001,49.90,2026-12-12T10:00:00Z\n' \
  >"${RUNTIME}/sources/orders_cdc.csv"
touch -d "@$((NOW - 600))" "${RUNTIME}/sources/orders_cdc.csv"

# inventory_snapshot: sano. Último éxito hace 2 horas, SLA 6 horas.
write_job_state "inventory_snapshot" "success" $((NOW - 7200)) $((NOW - 7100)) \
  180.25 80321 12045000 0
printf 'sku,warehouse,quantity\nSKU-1,WH-01,120\n' \
  >"${RUNTIME}/sources/inventory_snapshot.csv"
touch -d "@$((NOW - 10800))" "${RUNTIME}/sources/inventory_snapshot.csv"

# billing_reconcile: falló y está stale. SLA 1 hora, último éxito hace 3 horas.
write_job_state "billing_reconcile" "failed" $((NOW - 10800)) $((NOW - 600)) \
  12.75 0 910000 2
printf 'invoice_id,status,amount\nINV-001,paid,120.00\n' \
  >"${RUNTIME}/sources/billing_reconcile.csv"
touch -d "@$((NOW - 4000))" "${RUNTIME}/sources/billing_reconcile.csv"

# marketing_export: no crítico, falló. Sin archivo fuente configurado.
write_job_state "marketing_export" "failed" $((NOW - 18000)) $((NOW - 7200)) \
  0 0 220000 5

# Cola con backlog: el elemento más viejo supera max_age_seconds (1800s).
printf '{"job":"orders_cdc","id":1}\n' >"${RUNTIME}/queue/orders_pending/item-001.json"
printf '{"job":"orders_cdc","id":2}\n' >"${RUNTIME}/queue/orders_pending/item-002.json"
printf '{"job":"orders_cdc","id":3}\n' >"${RUNTIME}/queue/orders_pending/item-003.json"
touch -d "@$((NOW - 2700))" "${RUNTIME}/queue/orders_pending/item-001.json"
touch -d "@$((NOW - 1200))" "${RUNTIME}/queue/orders_pending/item-002.json"
touch -d "@$((NOW - 300))" "${RUNTIME}/queue/orders_pending/item-003.json"

# Cola vacía y saludable (el directorio ya fue creado arriba).

printf 'Datos demo creados en %s\n' "${RUNTIME}"
printf 'Siguiente paso: make healthcheck && make up\n'
