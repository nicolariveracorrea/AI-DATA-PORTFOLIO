#!/usr/bin/env bash
# Tests de scripts/etl_healthcheck.sh con fixtures deterministas.
# No requiere bats ni jq: Bash + Python stdlib.
set -uo pipefail

readonly ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly HEALTHCHECK="${ROOT_DIR}/scripts/etl_healthcheck.sh"
readonly FIXTURES="${ROOT_DIR}/tests/fixtures"
readonly NOW=1765000000

TESTS_TOTAL=0
TESTS_FAILED=0
CASE_DIR=""
STATE=""
HC_OUTPUT=""
HC_RC=0
TEST_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/chronos-healthcheck-tests.XXXXXX")"
cleanup() {
  rm -rf "${TEST_ROOT}"
}
trap cleanup EXIT

pass() {
  TESTS_TOTAL=$((TESTS_TOTAL + 1))
  printf 'ok   - %s\n' "$1"
}

fail() {
  TESTS_TOTAL=$((TESTS_TOTAL + 1))
  TESTS_FAILED=$((TESTS_FAILED + 1))
  printf 'FAIL - %s\n' "$1"
}

new_case() {
  CASE_DIR="$(mktemp -d "${TEST_ROOT}/case.XXXXXX")"
  mkdir -p "${CASE_DIR}/runtime/jobs" "${CASE_DIR}/runtime/sources"
  STATE="${CASE_DIR}/out/etl_state.json"
  HC_OUTPUT=""
  HC_RC=0
}

json_bool() {
  if [[ "$1" == "1" ]]; then
    printf 'true'
  else
    printf 'false'
  fi
}

# write_config NAME STATE_FILE SOURCE_FILE CRITICAL SLA EXPECTED SOURCE_MAX
#              [QUEUE_NAME QUEUE_PATH QUEUE_MAX_AGE QUEUE_CRITICAL]
write_config() {
  local name="$1" state_file="$2" source_file="$3" critical="$4"
  local sla="$5" expected="$6" source_max="$7"
  local queue_name="${8:-}" queue_path="${9:-}" queue_max="${10:-3600}"
  local queue_critical="${11:-0}"
  local source_json="" queues_json="[]"
  if [[ -n "${source_file}" ]]; then
    source_json=",
      \"source_file\": \"${source_file}\""
  fi
  if [[ -n "${queue_name}" ]]; then
    queues_json="[
    {
      \"name\": \"${queue_name}\",
      \"path\": \"${queue_path}\",
      \"max_age_seconds\": ${queue_max},
      \"critical\": $(json_bool "${queue_critical}")
    }
  ]"
  fi
  cat >"${CASE_DIR}/config.json" <<EOF
{
  "schema_version": 1,
  "jobs": [
    {
      "name": "${name}",
      "critical": $(json_bool "${critical}"),
      "state_file": "${state_file}"${source_json},
      "freshness_sla_seconds": ${sla},
      "expected_interval_seconds": ${expected},
      "source_max_age_seconds": ${source_max}
    }
  ],
  "queues": ${queues_json}
}
EOF
}

run_hc() {
  HC_OUTPUT="$("${HEALTHCHECK}" --config "${CASE_DIR}/config.json" \
    --output "${STATE}" --now "${NOW}" "$@" 2>&1)"
  HC_RC=$?
}

assert_rc() {
  local expected="$1" label="$2"
  if [[ "${HC_RC}" == "${expected}" ]]; then
    pass "${label}: exit ${expected}"
  else
    fail "${label}: esperado exit ${expected}, obtenido ${HC_RC} — ${HC_OUTPUT}"
  fi
}

assert_contains() {
  local needle="$1" label="$2"
  if [[ "${HC_OUTPUT}" == *"${needle}"* ]]; then
    pass "${label}"
  else
    fail "${label}: no se encontró '${needle}' en la salida"
  fi
}

assert_file() {
  local path="$1" label="$2"
  if [[ -f "${path}" ]]; then
    pass "${label}"
  else
    fail "${label}: no existe ${path}"
  fi
}

assert_file_absent() {
  local path="$1" label="$2"
  if [[ ! -e "${path}" ]]; then
    pass "${label}"
  else
    fail "${label}: existe ${path} y no debía"
  fi
}

assert_json_eq() {
  local path="$1" expected_json="$2" label="$3"
  if ! python3 - "${STATE}" "${path}" "${expected_json}" <<'PY'
import json
import sys

state_path, dotted_path, expected_raw = sys.argv[1:4]
try:
    with open(state_path, encoding="utf-8") as handle:
        value = json.load(handle)
    for part in dotted_path.split("."):
        if isinstance(value, list):
            value = value[int(part)]
        else:
            value = value[part]
    expected = json.loads(expected_raw)
except Exception as exc:  # noqa: BLE001
    print(f"error leyendo {state_path}:{dotted_path}: {exc}", file=sys.stderr)
    raise SystemExit(1)
if value != expected:
    print(f"{dotted_path}: esperado {expected!r}, obtenido {value!r}", file=sys.stderr)
    raise SystemExit(1)
PY
  then
    fail "${label} (${path})"
  else
    pass "${label}"
  fi
}

assert_valid_json() {
  if python3 -m json.tool "${STATE}" >/dev/null 2>&1; then
    pass "estado JSON parseable"
  else
    fail "estado JSON inválido"
  fi
}

# ---------------------------------------------------------------------------
# 1. Job sano, fuente fresca, sin colas.
# ---------------------------------------------------------------------------
new_case
cp "${FIXTURES}/jobs/healthy.json" "${CASE_DIR}/runtime/jobs/orders.json"
cp "${FIXTURES}/sources/orders.csv" "${CASE_DIR}/runtime/sources/orders.csv"
touch -d "@$((NOW - 60))" "${CASE_DIR}/runtime/sources/orders.csv"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" \
  "${CASE_DIR}/runtime/sources/orders.csv" 1 1800 900 3600
run_hc
assert_rc 0 "job sano"
assert_file "${STATE}" "job sano escribe estado"
assert_valid_json
assert_contains "RESULTADO: OK" "reporte OK"
assert_json_eq "generated_at" "${NOW}" "generated_at usa --now"
assert_json_eq "mode" '"apply"' "modo apply"
assert_json_eq "jobs.0.status" '"ok"' "status ok"
assert_json_eq "jobs.0.healthy" "true" "healthy true"
assert_json_eq "jobs.0.state_valid" "true" "state_valid true"
assert_json_eq "jobs.0.freshness_seconds" "480" "freshness calculada"
assert_json_eq "jobs.0.source_present" "true" "fuente presente"
assert_json_eq "jobs.0.source_age_seconds" "60" "edad de fuente"
assert_json_eq "jobs.0.rows_processed" "12450" "filas última ejecución"
assert_json_eq "summary.jobs_total" "1" "summary jobs_total"
assert_json_eq "summary.healthy" "1" "summary healthy"
assert_json_eq "generator.exit_code" "0" "generator exit_code"

# ---------------------------------------------------------------------------
# 2. Fallo no crítico -> exit 1.
# ---------------------------------------------------------------------------
new_case
cp "${FIXTURES}/jobs/failed.json" "${CASE_DIR}/runtime/jobs/billing.json"
write_config "billing_etl" "${CASE_DIR}/runtime/jobs/billing.json" "" 0 3600 1800 0
run_hc
assert_rc 1 "fallo no crítico"
assert_contains "RESULTADO: DEGRADADO" "reporte degradado"
assert_json_eq "jobs.0.status" '"failed"' "status failed"
assert_json_eq "jobs.0.healthy" "false" "failed no saludable"
assert_json_eq "jobs.0.failures_total" "2" "fallos acumulados"
assert_json_eq "summary.critical_unhealthy" "0" "sin críticos no saludables"

# ---------------------------------------------------------------------------
# 3. Job stale crítico -> exit 2 y freshness fuera de SLA.
# ---------------------------------------------------------------------------
new_case
cp "${FIXTURES}/jobs/stale.json" "${CASE_DIR}/runtime/jobs/orders.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 3600 900 0
run_hc
assert_rc 2 "job stale crítico"
assert_contains "RESULTADO: FALLO CRÍTICO" "reporte crítico"
assert_json_eq "jobs.0.status" '"stale"' "status stale"
assert_json_eq "jobs.0.freshness_seconds" "7200" "freshness stale"
assert_json_eq "summary.stale" "1" "summary stale"

# ---------------------------------------------------------------------------
# 4. Estado ausente e inválido.
# ---------------------------------------------------------------------------
new_case
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/missing.json" "" 1 1800 900 0
run_hc
assert_rc 2 "estado ausente crítico"
assert_json_eq "jobs.0.status" '"missing"' "status missing"
assert_json_eq "jobs.0.state_valid" "false" "state_valid false missing"
assert_json_eq "jobs.0.last_success_timestamp" "0" "sin last_success"
assert_json_eq "jobs.0.freshness_seconds" "null" "freshness null sin éxito"

new_case
cp "${FIXTURES}/jobs/invalid.json" "${CASE_DIR}/runtime/jobs/orders.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 900 0
run_hc
assert_rc 2 "estado inválido crítico"
assert_json_eq "jobs.0.status" '"invalid"' "status invalid"
assert_json_eq "jobs.0.state_valid" "false" "state_valid false inválido"
assert_json_eq "jobs.0.last_status" '"unknown"' "last_status unknown inválido"

# ---------------------------------------------------------------------------
# 5. Fuente ausente y fuente demasiado vieja.
# ---------------------------------------------------------------------------
new_case
cp "${FIXTURES}/jobs/healthy.json" "${CASE_DIR}/runtime/jobs/orders.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" \
  "${CASE_DIR}/runtime/sources/nope.csv" 1 1800 900 3600
run_hc
assert_rc 2 "fuente ausente crítico"
assert_json_eq "jobs.0.status" '"source_missing"' "status source_missing"
assert_json_eq "jobs.0.source_present" "false" "source_present false"

new_case
cp "${FIXTURES}/jobs/healthy.json" "${CASE_DIR}/runtime/jobs/orders.json"
cp "${FIXTURES}/sources/orders.csv" "${CASE_DIR}/runtime/sources/orders.csv"
touch -d "@$((NOW - 4000))" "${CASE_DIR}/runtime/sources/orders.csv"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" \
  "${CASE_DIR}/runtime/sources/orders.csv" 1 1800 900 1800
run_hc
assert_rc 2 "fuente vieja crítico"
assert_json_eq "jobs.0.status" '"source_stale"' "status source_stale"
assert_json_eq "jobs.0.source_age_seconds" "4000" "source_age exacta"

# ---------------------------------------------------------------------------
# 6. Nunca exitoso y ejecución en curso.
# ---------------------------------------------------------------------------
new_case
cp "${FIXTURES}/jobs/never-succeeded.json" "${CASE_DIR}/runtime/jobs/orders.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 900 0
run_hc
assert_rc 2 "nunca exitoso"
assert_json_eq "jobs.0.status" '"never_succeeded"' "status never_succeeded"
assert_json_eq "jobs.0.freshness_seconds" "null" "freshness null nunca"

new_case
cp "${FIXTURES}/jobs/running.json" "${CASE_DIR}/runtime/jobs/orders.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 300 0
run_hc
assert_rc 2 "running no es saludable"
assert_json_eq "jobs.0.status" '"running"' "status running"
assert_json_eq "jobs.0.last_status" '"running"' "last_status running"

# ---------------------------------------------------------------------------
# 7. Colas: backlog, vacía y directorio ausente.
# ---------------------------------------------------------------------------
new_case
cp "${FIXTURES}/jobs/healthy.json" "${CASE_DIR}/runtime/jobs/orders.json"
mkdir -p "${CASE_DIR}/runtime/queue/pending"
printf '{}\n' >"${CASE_DIR}/runtime/queue/pending/item.json"
touch -d "@$((NOW - 3600))" "${CASE_DIR}/runtime/queue/pending/item.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 900 0 \
  "pending" "${CASE_DIR}/runtime/queue/pending" 1800 1
run_hc
assert_rc 2 "backlog de cola crítico"
assert_json_eq "queues.0.present" "true" "cola presente"
assert_json_eq "queues.0.depth" "1" "profundidad de cola"
assert_json_eq "queues.0.oldest_item_age_seconds" "3600" "edad cola"
assert_json_eq "queues.0.lagging" "true" "cola lagging"
assert_json_eq "summary.queues_lagging" "1" "summary queue backlog"

new_case
cp "${FIXTURES}/jobs/healthy.json" "${CASE_DIR}/runtime/jobs/orders.json"
mkdir -p "${CASE_DIR}/runtime/queue/empty"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 900 0 \
  "empty" "${CASE_DIR}/runtime/queue/empty" 1800 1
run_hc
assert_rc 0 "cola vacía saludable"
assert_json_eq "queues.0.depth" "0" "cola vacía depth"
assert_json_eq "queues.0.oldest_item_age_seconds" "null" "cola vacía sin edad"
assert_json_eq "queues.0.lagging" "false" "cola vacía no lagging"

new_case
cp "${FIXTURES}/jobs/healthy.json" "${CASE_DIR}/runtime/jobs/orders.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 900 0 \
  "missing" "${CASE_DIR}/runtime/queue/no-existe" 1800 0
run_hc
assert_rc 1 "cola ausente no crítica degrada"
assert_json_eq "queues.0.present" "false" "cola ausente present"
assert_json_eq "queues.0.lagging" "true" "cola ausente lagging"

# ---------------------------------------------------------------------------
# 8. Dry-run no debe escribir ni modificar el estado.
# ---------------------------------------------------------------------------
new_case
cp "${FIXTURES}/jobs/healthy.json" "${CASE_DIR}/runtime/jobs/orders.json"
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 900 0
run_hc --dry-run
assert_rc 0 "dry-run exit 0"
assert_contains "Dry-run: no se escribió estado." "dry-run avisa"
assert_file_absent "${STATE}" "dry-run no escribe estado"
assert_file_absent "${CASE_DIR}/out" "dry-run no crea directorio de salida"

run_hc
assert_rc 0 "apply previo a dry-run"
inode_before="$(stat -c %i "${STATE}")"
run_hc --dry-run
assert_rc 0 "segundo dry-run"
inode_after="$(stat -c %i "${STATE}")"
if [[ "${inode_before}" == "${inode_after}" ]]; then
  pass "dry-run no reemplaza el estado existente"
else
  fail "dry-run reemplazó el estado existente"
fi

# ---------------------------------------------------------------------------
# 9. Configuración inválida y argumentos inválidos.
# ---------------------------------------------------------------------------
new_case
mkdir -p "${CASE_DIR}/out"
printf 'sentinel\n' >"${STATE}"
printf '{"schema_version": 2, "jobs": []}\n' >"${CASE_DIR}/config.json"
run_hc
assert_rc 2 "schema inválido"
assert_contains "configuración de jobs inválida" "error de config visible"
if [[ "$(cat "${STATE}")" == "sentinel" ]]; then
  pass "config inválida no pisa el estado existente"
else
  fail "config inválida modificó el estado existente"
fi

new_case
write_config "orders_etl" "${CASE_DIR}/runtime/jobs/orders.json" "" 1 1800 900 0
set +e
HC_OUTPUT="$("${HEALTHCHECK}" --config "${CASE_DIR}/config.json" \
  --output "${STATE}" --now no-es-epoch 2>&1)"
HC_RC=$?
set -e
assert_rc 2 "--now inválido"
assert_file_absent "${STATE}" "--now inválido no escribe"

set +e
HC_OUTPUT="$("${HEALTHCHECK}" --version 2>&1)"
HC_RC=$?
set -e
assert_rc 0 "--version"
assert_contains "etl_healthcheck 1.0.0" "--version muestra versión"

set +e
HC_OUTPUT="$("${HEALTHCHECK}" --help 2>&1)"
HC_RC=$?
set -e
assert_rc 0 "--help"
assert_contains "Uso: etl_healthcheck.sh" "--help muestra uso"

# ---------------------------------------------------------------------------
# 10. Sintaxis Bash y helper Python.
# ---------------------------------------------------------------------------
for script in "${ROOT_DIR}"/scripts/*.sh "${ROOT_DIR}"/tests/*.sh; do
  if bash -n "${script}"; then
    pass "bash -n $(basename "${script}")"
  else
    fail "bash -n $(basename "${script}")"
  fi
done
if python3 -m py_compile "${ROOT_DIR}/scripts/healthcheck_json.py"; then
  pass "py_compile healthcheck_json.py"
else
  fail "py_compile healthcheck_json.py"
fi

printf '\nResultado: %s assertions, %s fallidas\n' "${TESTS_TOTAL}" "${TESTS_FAILED}"
if [[ "${TESTS_FAILED}" -gt 0 ]]; then
  exit 1
fi
exit 0
