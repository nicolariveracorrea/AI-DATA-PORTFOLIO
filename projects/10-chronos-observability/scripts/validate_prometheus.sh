#!/usr/bin/env bash
# Valida configuración de Prometheus, reglas, unit tests y Alertmanager.
#
# Estrategia:
#   1. promtool/amtool locales (PATH o .tools/).
#   2. Docker, si el daemon es accesible.
#   3. SKIP con mensaje claro (exit 0) si no hay ninguna opción.
set -uo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
readonly PROM_DIR="${ROOT_DIR}/prometheus"
readonly AM_CONFIG="${ROOT_DIR}/alertmanager/alertmanager.yml"
readonly TEST_FILES=(
  "${PROM_DIR}/tests/etl_rules_test.yml"
  "${PROM_DIR}/tests/host_rules_test.yml"
)

PROMTOOL="${PROMTOOL:-}"
AMTOOL="${AMTOOL:-}"
if [[ -z "${PROMTOOL}" && -x "${ROOT_DIR}/.tools/promtool" ]]; then
  PROMTOOL="${ROOT_DIR}/.tools/promtool"
fi
if [[ -z "${PROMTOOL}" ]] && command -v promtool >/dev/null 2>&1; then
  PROMTOOL="$(command -v promtool)"
fi
if [[ -z "${AMTOOL}" && -x "${ROOT_DIR}/.tools/amtool" ]]; then
  AMTOOL="${ROOT_DIR}/.tools/amtool"
fi
if [[ -z "${AMTOOL}" ]] && command -v amtool >/dev/null 2>&1; then
  AMTOOL="$(command -v amtool)"
fi

if [[ -n "${PROMTOOL}" ]]; then
  if [[ ! -x "${PROMTOOL}" ]]; then
    printf 'ERROR: PROMTOOL no es ejecutable: %s\n' "${PROMTOOL}" >&2
    exit 1
  fi

  printf '== promtool: %s ==\n' "$("${PROMTOOL}" --version | head -1)"
  TMP_CONFIG="$(mktemp "${TMPDIR:-/tmp}/chronos-prometheus.XXXXXX.yml")"
  cleanup() {
    rm -f "${TMP_CONFIG}"
  }
  trap cleanup EXIT

  # La config versionada usa rutas absolutas del contenedor
  # (/etc/prometheus). Para validar localmente se reescriben a este repo.
  sed "s|/etc/prometheus|${PROM_DIR}|g" "${PROM_DIR}/prometheus.yml" >"${TMP_CONFIG}"
  if ! "${PROMTOOL}" check config "${TMP_CONFIG}"; then
    printf 'ERROR: configuración de Prometheus inválida\n' >&2
    exit 1
  fi
  if ! "${PROMTOOL}" check rules "${PROM_DIR}"/rules/*.yml; then
    printf 'ERROR: reglas inválidas\n' >&2
    exit 1
  fi
  if ! "${PROMTOOL}" test rules "${TEST_FILES[@]}"; then
    printf 'ERROR: unit tests de reglas fallaron\n' >&2
    exit 1
  fi

  if [[ -n "${AMTOOL}" ]]; then
    printf '== amtool: %s ==\n' "$("${AMTOOL}" --version | head -1)"
    if ! "${AMTOOL}" check-config "${AM_CONFIG}"; then
      printf 'ERROR: configuración de Alertmanager inválida\n' >&2
      exit 1
    fi
  else
    printf 'SKIP: amtool no disponible; configuración de Alertmanager no validada\n'
  fi
  printf 'OK: Prometheus, reglas y unit tests validados\n'
  exit 0
fi

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  printf '== promtool vía Docker (prom/prometheus:v2.55.1) ==\n'
  if ! docker run --rm \
    -v "${PROM_DIR}:/etc/prometheus:ro" \
    -w /etc/prometheus \
    --entrypoint promtool \
    prom/prometheus:v2.55.1 check config /etc/prometheus/prometheus.yml; then
    printf 'ERROR: configuración de Prometheus inválida (Docker)\n' >&2
    exit 1
  fi
  if ! docker run --rm \
    -v "${PROM_DIR}:/etc/prometheus:ro" \
    -w /etc/prometheus \
    --entrypoint promtool \
    prom/prometheus:v2.55.1 check rules /etc/prometheus/rules/recording.yml /etc/prometheus/rules/alerts.yml; then
    printf 'ERROR: reglas inválidas (Docker)\n' >&2
    exit 1
  fi
  if ! docker run --rm \
    -v "${PROM_DIR}:/etc/prometheus:ro" \
    -w /etc/prometheus \
    --entrypoint promtool \
    prom/prometheus:v2.55.1 test rules \
    /etc/prometheus/tests/etl_rules_test.yml \
    /etc/prometheus/tests/host_rules_test.yml; then
    printf 'ERROR: unit tests de reglas fallaron (Docker)\n' >&2
    exit 1
  fi
  printf '== amtool vía Docker (prom/alertmanager:v0.27.0) ==\n'
  if ! docker run --rm \
    -v "${ROOT_DIR}/alertmanager:/etc/alertmanager:ro" \
    --entrypoint amtool \
    prom/alertmanager:v0.27.0 check-config /etc/alertmanager/alertmanager.yml; then
    printf 'ERROR: configuración de Alertmanager inválida (Docker)\n' >&2
    exit 1
  fi
  printf 'OK: Prometheus, reglas y Alertmanager validados con Docker\n'
  exit 0
fi

printf 'SKIP: promtool/amtool no instalados y Docker no accesible.\n'
printf '      Ejecutar `make tools` (descarga local) o `newgrp docker -c ...`.\n'
exit 0
