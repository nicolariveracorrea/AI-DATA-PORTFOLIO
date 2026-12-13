#!/usr/bin/env bash
# CHRONOS ETL healthcheck.
#
# Valida frescura, estado individual y archivos fuente de jobs ETL, revisa
# colas basadas en archivos y genera el JSON que consume el exporter.
# Pensado para cron: es idempotente y escribe el estado de forma atómica.
set -uo pipefail

readonly SCRIPT_VERSION="1.0.0"
readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
readonly HELPER="${SCRIPT_DIR}/healthcheck_json.py"

CONFIG_FILE="${ROOT_DIR}/config/etl_jobs.json"
OUTPUT_FILE="${ROOT_DIR}/runtime/etl_state.json"
NOW_OVERRIDE=""
DRY_RUN=0
QUIET=0
PYTHON_BIN="${PYTHON_BIN:-python3}"

usage() {
  cat <<'EOF'
Uso: etl_healthcheck.sh [opciones]

Opciones:
  --config PATH    Configuración JSON de jobs y colas.
                   Default: config/etl_jobs.json
  --output PATH    JSON agregado de salida.
                   Default: runtime/etl_state.json
  --now EPOCH      Timestamp Unix para pruebas deterministas.
  --dry-run        Calcula y muestra el resultado sin escribir estado.
  --quiet          No imprime el reporte humano (los errores van a stderr).
  --version        Muestra la versión.
  -h, --help       Muestra esta ayuda.

Exit codes:
  0  todos los jobs y colas están saludables
  1  hay degradación no crítica
  2  hay fallo crítico, configuración inválida o error de escritura

Integración cron (cada minuto):
  * * * * * cd /ruta/10-chronos-observability && \
    ./scripts/etl_healthcheck.sh --quiet >> /var/log/chronos-healthcheck.log 2>&1
EOF
}

log_error() {
  printf 'ERROR: %s\n' "$*" >&2
}

resolve_cli_path() {
  local path="$1"
  if [[ "${path}" == /* ]]; then
    printf '%s' "${path}"
  else
    printf '%s/%s' "${PWD}" "${path}"
  fi
}

resolve_project_path() {
  local path="$1"
  if [[ "${path}" == /* ]]; then
    printf '%s' "${path}"
  else
    printf '%s/%s' "${ROOT_DIR}" "${path}"
  fi
}

now_ms() {
  local value
  value="$(date +%s%3N 2>/dev/null || true)"
  if [[ "${value}" =~ ^[0-9]+$ ]]; then
    printf '%s' "${value}"
  else
    printf '%s000' "$(date +%s)"
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config)
      [[ $# -ge 2 ]] || { log_error "--config requiere un valor"; exit 2; }
      CONFIG_FILE="$(resolve_cli_path "$2")"
      shift 2
      ;;
    --output)
      [[ $# -ge 2 ]] || { log_error "--output requiere un valor"; exit 2; }
      OUTPUT_FILE="$(resolve_cli_path "$2")"
      shift 2
      ;;
    --now)
      [[ $# -ge 2 ]] || { log_error "--now requiere un valor"; exit 2; }
      NOW_OVERRIDE="$2"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --quiet)
      QUIET=1
      shift
      ;;
    --version)
      printf 'chronos etl_healthcheck %s\n' "${SCRIPT_VERSION}"
      exit 0
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      log_error "opción desconocida: $1"
      usage >&2
      exit 2
      ;;
  esac
done

for command in python3 find stat date mktemp; do
  if ! command -v "${command}" >/dev/null 2>&1; then
    log_error "falta el comando requerido: ${command}"
    exit 2
  fi
done

if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
  log_error "falta python3 (o PYTHON_BIN no es ejecutable)"
  exit 2
fi

if [[ ! -r "${CONFIG_FILE}" ]]; then
  log_error "no se puede leer la configuración: ${CONFIG_FILE}"
  exit 2
fi

if ! date +%s >/dev/null 2>&1; then
  log_error "date no soporta timestamps Unix"
  exit 2
fi

if [[ -n "${NOW_OVERRIDE}" ]]; then
  if [[ ! "${NOW_OVERRIDE}" =~ ^[0-9]+$ ]] || [[ "${NOW_OVERRIDE}" -le 0 ]]; then
    log_error "--now debe ser un timestamp Unix positivo"
    exit 2
  fi
  NOW="${NOW_OVERRIDE}"
else
  NOW="$(date +%s)"
fi
readonly NOW

START_MS="$(now_ms)"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/chronos-healthcheck.XXXXXX")" || {
  log_error "no se pudo crear directorio temporal"
  exit 2
}
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

JOBS_TSV="${TMP_DIR}/jobs.tsv"
QUEUES_TSV="${TMP_DIR}/queues.tsv"
RENDERED_STATE="${TMP_DIR}/etl_state.json"
: >"${JOBS_TSV}"
: >"${QUEUES_TSV}"

if ! "${PYTHON_BIN}" "${HELPER}" config-jobs "${CONFIG_FILE}" \
  >"${TMP_DIR}/config_jobs.tsv" 2>"${TMP_DIR}/config_jobs.err"; then
  log_error "configuración de jobs inválida: $(tr '\n' ' ' <"${TMP_DIR}/config_jobs.err")"
  exit 2
fi
if ! "${PYTHON_BIN}" "${HELPER}" config-queues "${CONFIG_FILE}" \
  >"${TMP_DIR}/config_queues.tsv" 2>"${TMP_DIR}/config_queues.err"; then
  log_error "configuración de colas inválida: $(tr '\n' ' ' <"${TMP_DIR}/config_queues.err")"
  exit 2
fi

readonly EXIT_OK=0
readonly EXIT_DEGRADED=1
readonly EXIT_CRITICAL=2
EXIT_CODE="${EXIT_OK}"
JOBS_TOTAL=0
JOBS_HEALTHY=0
JOBS_STALE=0
JOBS_FAILING=0
QUEUES_TOTAL=0
QUEUES_LAGGING=0
REPORT_ROWS=""

record_unhealthy() {
  local critical="$1"
  if [[ "${critical}" == "1" ]]; then
    EXIT_CODE="${EXIT_CRITICAL}"
  elif [[ "${EXIT_CODE}" -lt "${EXIT_DEGRADED}" ]]; then
    EXIT_CODE="${EXIT_DEGRADED}"
  fi
}

while IFS=$'\t' read -r name critical state_file source_file sla expected source_max_age; do
  [[ -z "${name}" ]] && continue
  JOBS_TOTAL=$((JOBS_TOTAL + 1))

  state_path="$(resolve_project_path "${state_file}")"
  source_path=""
  source_present=-1
  source_age=-1
  state_valid=0
  last_status="unknown"
  last_success=0
  last_run=0
  duration=0
  rows_processed=0
  rows_total=0
  failures=0
  freshness=-1
  status="unknown"
  message="unknown"
  healthy=0

  if [[ -n "${source_file}" && "${source_file}" != "-" ]]; then
    source_path="$(resolve_project_path "${source_file}")"
    if [[ -f "${source_path}" ]]; then
      source_present=1
      source_mtime="$(stat -c %Y -- "${source_path}" 2>/dev/null || true)"
      if [[ "${source_mtime}" =~ ^[0-9]+$ ]]; then
        source_age=$((NOW - source_mtime))
        [[ "${source_age}" -lt 0 ]] && source_age=0
      else
        source_present=0
        message="source_stat_failed"
      fi
    else
      source_present=0
    fi
  else
    source_file="-"
  fi

  if [[ ! -e "${state_path}" ]]; then
    state_valid=0
    status="missing"
    message="state_file_missing"
  elif [[ ! -f "${state_path}" ]]; then
    state_valid=0
    status="invalid"
    message="state_file_not_regular"
  else
    if ! state_row="$("${PYTHON_BIN}" "${HELPER}" state-fields "${state_path}" 2>/dev/null)"; then
      state_row=$'0\tunknown\t0\t0\t0\t0\t0\t0\thelper_failed'
    fi
    IFS=$'\t' read -r state_valid last_status last_success last_run duration \
      rows_processed rows_total failures state_error <<<"${state_row}"
    if [[ "${state_valid}" != "1" ]]; then
      status="invalid"
      message="${state_error:-state_file_invalid}"
      last_status="unknown"
      last_success=0
      last_run=0
      duration=0
      rows_processed=0
      rows_total=0
      failures=0
    fi
  fi

  if [[ "${state_valid}" == "1" ]]; then
    if [[ "${last_success}" -gt 0 ]]; then
      freshness=$((NOW - last_success))
      [[ "${freshness}" -lt 0 ]] && freshness=0
    fi

    if [[ -n "${source_path}" && "${source_present}" != "1" ]]; then
      status="source_missing"
      message="source_file_missing"
    elif [[ -n "${source_path}" && "${source_max_age}" -gt 0 && "${source_age}" -gt "${source_max_age}" ]]; then
      status="source_stale"
      message="source_file_stale"
    elif [[ "${last_status}" == "failed" ]]; then
      status="failed"
      message="last_run_failed"
    elif [[ "${last_status}" == "running" ]]; then
      run_age=$((NOW - last_run))
      [[ "${run_age}" -lt 0 ]] && run_age=0
      if [[ "${last_run}" -gt 0 && "${run_age}" -le "${expected}" ]]; then
        status="running"
        message="last_run_running"
      else
        status="stuck"
        message="run_exceeded_expected_interval"
      fi
    elif [[ "${last_status}" == "unknown" ]]; then
      status="unknown"
      message="last_status_unknown"
    elif [[ "${last_success}" -eq 0 ]]; then
      status="never_succeeded"
      message="no_success_timestamp"
    elif [[ "${freshness}" -gt "${sla}" ]]; then
      status="stale"
      message="freshness_sla_exceeded"
    else
      status="ok"
      message="ok"
      healthy=1
      JOBS_HEALTHY=$((JOBS_HEALTHY + 1))
    fi
  fi

  if [[ "${healthy}" != "1" ]]; then
    record_unhealthy "${critical}"
    case "${status}" in
      stale) JOBS_STALE=$((JOBS_STALE + 1)) ;;
      failed|missing|invalid|never_succeeded|source_missing|source_stale|stuck)
        JOBS_FAILING=$((JOBS_FAILING + 1))
        ;;
    esac
  fi

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "${name}" "${status}" "${healthy}" "${critical}" "${state_valid}" \
    "${last_status}" "${last_success}" "${last_run}" "${duration}" \
    "${rows_processed}" "${rows_total}" "${failures}" "${expected}" "${sla}" \
    "${freshness}" "${source_file}" "${source_present}" "${source_age}" \
    "${message}" >>"${JOBS_TSV}"

  REPORT_ROWS+="$(printf '%-20s %-14s %-9s %-8s %-10s %s' \
    "${name}" "${status}" "${freshness}" "${failures}" "${source_present}" "${message}")"$'\n'
done <"${TMP_DIR}/config_jobs.tsv"

while IFS=$'\t' read -r queue_name queue_path max_age queue_critical; do
  [[ -z "${queue_name}" ]] && continue
  QUEUES_TOTAL=$((QUEUES_TOTAL + 1))
  resolved_queue="$(resolve_project_path "${queue_path}")"
  present=0
  depth=0
  oldest=0
  oldest_age=-1
  lagging=0
  queue_message="ok"

  if [[ -d "${resolved_queue}" ]]; then
    present=1
    while IFS= read -r -d '' item; do
      depth=$((depth + 1))
      mtime="$(stat -c %Y -- "${item}" 2>/dev/null || true)"
      if [[ "${mtime}" =~ ^[0-9]+$ ]] && [[ "${mtime}" -gt 0 ]]; then
        if [[ "${oldest}" -eq 0 || "${mtime}" -lt "${oldest}" ]]; then
          oldest="${mtime}"
        fi
      fi
    done < <(find "${resolved_queue}" -mindepth 1 -maxdepth 1 -type f -print0 2>/dev/null)
    if [[ "${oldest}" -gt 0 ]]; then
      oldest_age=$((NOW - oldest))
      [[ "${oldest_age}" -lt 0 ]] && oldest_age=0
      if [[ "${oldest_age}" -gt "${max_age}" ]]; then
        lagging=1
        queue_message="queue_backlog"
      fi
    fi
  else
    present=0
    lagging=1
    queue_message="queue_directory_missing"
  fi

  if [[ "${lagging}" == "1" ]]; then
    QUEUES_LAGGING=$((QUEUES_LAGGING + 1))
    record_unhealthy "${queue_critical}"
  fi

  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "${queue_name}" "${queue_path}" "${present}" "${depth}" "${oldest_age}" \
    "${max_age}" "${lagging}" "${queue_message}" >>"${QUEUES_TSV}"

  REPORT_ROWS+="$(printf '%-20s %-14s %-9s %-8s %-10s %s' \
    "queue:${queue_name}" "$([[ ${lagging} == 1 ]] && echo lagging || echo ok)" \
    "${oldest_age}" "-" "${depth}" "${queue_message}")"$'\n'
done <"${TMP_DIR}/config_queues.tsv"

HOSTNAME_VALUE="$(hostname -s 2>/dev/null || uname -n 2>/dev/null || echo unknown)"
HOSTNAME_VALUE="$(printf '%s' "${HOSTNAME_VALUE}" | tr -d '\t\r\n' | cut -c1-128)"
CONFIG_DISPLAY="${CONFIG_FILE#"${ROOT_DIR}/"}"
END_MS="$(now_ms)"
DURATION_MS=$((END_MS - START_MS))
[[ "${DURATION_MS}" -lt 0 ]] && DURATION_MS=0

MODE="apply"
[[ "${DRY_RUN}" == "1" ]] && MODE="dry-run"

if ! "${PYTHON_BIN}" "${HELPER}" render \
  --generated-at "${NOW}" \
  --mode "${MODE}" \
  --duration-ms "${DURATION_MS}" \
  --host "${HOSTNAME_VALUE}" \
  --config "${CONFIG_DISPLAY}" \
  --version "${SCRIPT_VERSION}" \
  --exit-code "${EXIT_CODE}" \
  --jobs-tsv "${JOBS_TSV}" \
  --queues-tsv "${QUEUES_TSV}" \
  >"${RENDERED_STATE}" 2>"${TMP_DIR}/render.err"; then
  log_error "no se pudo renderizar el estado: $(tr '\n' ' ' <"${TMP_DIR}/render.err")"
  exit 2
fi

if [[ "${DRY_RUN}" == "0" ]]; then
  OUTPUT_DIR="$(dirname "${OUTPUT_FILE}")"
  if ! mkdir -p "${OUTPUT_DIR}"; then
    log_error "no se pudo crear el directorio de salida: ${OUTPUT_DIR}"
    exit 2
  fi
  OUTPUT_TMP="$(mktemp "${OUTPUT_DIR}/.etl_state.XXXXXX")" || {
    log_error "no se pudo crear archivo temporal en ${OUTPUT_DIR}"
    exit 2
  }
  if ! cp "${RENDERED_STATE}" "${OUTPUT_TMP}"; then
    rm -f "${OUTPUT_TMP}"
    log_error "no se pudo preparar el estado de salida"
    exit 2
  fi
  chmod 0644 "${OUTPUT_TMP}" 2>/dev/null || true
  if ! mv -f "${OUTPUT_TMP}" "${OUTPUT_FILE}"; then
    rm -f "${OUTPUT_TMP}"
    log_error "no se pudo escribir el estado: ${OUTPUT_FILE}"
    exit 2
  fi
fi

if [[ "${QUIET}" == "0" ]]; then
  printf 'CHRONOS ETL healthcheck %s — %s (modo %s)\n' \
    "${SCRIPT_VERSION}" "$(date -u -d "@${NOW}" '+%Y-%m-%dT%H:%M:%SZ' 2>/dev/null || echo "@${NOW}")" "${MODE}"
  printf '%-20s %-14s %-9s %-8s %-10s %s\n' \
    "JOB/COLA" "ESTADO" "FRESH(s)" "FALLOS" "FUENTE" "DETALLE"
  printf '%s' "${REPORT_ROWS}"
  printf 'Jobs: %s total, %s saludables, %s stale, %s fallando. Colas: %s total, %s con backlog.\n' \
    "${JOBS_TOTAL}" "${JOBS_HEALTHY}" "${JOBS_STALE}" "${JOBS_FAILING}" \
    "${QUEUES_TOTAL}" "${QUEUES_LAGGING}"
  case "${EXIT_CODE}" in
    0) printf 'RESULTADO: OK (exit 0)\n' ;;
    1) printf 'RESULTADO: DEGRADADO (exit 1)\n' ;;
    *) printf 'RESULTADO: FALLO CRÍTICO (exit 2)\n' ;;
  esac
  if [[ "${DRY_RUN}" == "0" ]]; then
    printf 'Estado escrito: %s\n' "${OUTPUT_FILE}"
  else
    printf 'Dry-run: no se escribió estado.\n'
  fi
fi

exit "${EXIT_CODE}"
