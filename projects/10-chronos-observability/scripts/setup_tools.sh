#!/usr/bin/env bash
# Descarga promtool y amtool en .tools/ para validar reglas sin Docker.
# Es opcional: `make test` usa Docker si está disponible o hace skip.
set -euo pipefail

readonly SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
readonly TOOLS_DIR="${TOOLS_DIR:-${ROOT_DIR}/.tools}"
readonly PROM_VERSION="${PROMETHEUS_VERSION:-2.55.1}"
readonly AM_VERSION="${ALERTMANAGER_VERSION:-0.27.0}"

for command in curl tar sha256sum uname mktemp install; do
  command -v "${command}" >/dev/null 2>&1 || {
    printf 'ERROR: falta %s\n' "${command}" >&2
    exit 1
  }
done

case "$(uname -m)" in
  x86_64|amd64) ARCH="amd64" ;;
  aarch64|arm64) ARCH="arm64" ;;
  *)
    printf 'ERROR: arquitectura no soportada: %s\n' "$(uname -m)" >&2
    exit 1
    ;;
esac

BASE="https://github.com/prometheus"
PROM_TARBALL="prometheus-${PROM_VERSION}.linux-${ARCH}.tar.gz"
AM_TARBALL="alertmanager-${AM_VERSION}.linux-${ARCH}.tar.gz"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/chronos-tools.XXXXXX")"
cleanup() {
  rm -rf "${TMP_DIR}"
}
trap cleanup EXIT

fetch() {
  local url="$1" output="$2"
  curl -fsSL "${url}" -o "${output}"
}

verify_sha() {
  local file="$1" checksums="$2" filename="$3"
  local expected actual
  expected="$(awk -v name="${filename}" '$2 == name {print $1}' "${checksums}")"
  if [[ -z "${expected}" ]]; then
    printf 'ERROR: no hay checksum para %s\n' "${filename}" >&2
    return 1
  fi
  actual="$(sha256sum "${file}" | awk '{print $1}')"
  if [[ "${expected}" != "${actual}" ]]; then
    printf 'ERROR: checksum inválido para %s\n' "${filename}" >&2
    return 1
  fi
}

mkdir -p "${TOOLS_DIR}"

printf 'Descargando promtool %s (%s)...\n' "${PROM_VERSION}" "${ARCH}"
fetch "${BASE}/prometheus/releases/download/v${PROM_VERSION}/${PROM_TARBALL}" "${TMP_DIR}/${PROM_TARBALL}"
fetch "${BASE}/prometheus/releases/download/v${PROM_VERSION}/sha256sums.txt" "${TMP_DIR}/prom.sha256"
verify_sha "${TMP_DIR}/${PROM_TARBALL}" "${TMP_DIR}/prom.sha256" "${PROM_TARBALL}"
tar -xzf "${TMP_DIR}/${PROM_TARBALL}" -C "${TMP_DIR}" --strip-components=1 \
  "prometheus-${PROM_VERSION}.linux-${ARCH}/promtool"
install -m 0755 "${TMP_DIR}/promtool" "${TOOLS_DIR}/promtool"

printf 'Descargando amtool %s (%s)...\n' "${AM_VERSION}" "${ARCH}"
fetch "${BASE}/alertmanager/releases/download/v${AM_VERSION}/${AM_TARBALL}" "${TMP_DIR}/${AM_TARBALL}"
fetch "${BASE}/alertmanager/releases/download/v${AM_VERSION}/sha256sums.txt" "${TMP_DIR}/am.sha256"
verify_sha "${TMP_DIR}/${AM_TARBALL}" "${TMP_DIR}/am.sha256" "${AM_TARBALL}"
tar -xzf "${TMP_DIR}/${AM_TARBALL}" -C "${TMP_DIR}" --strip-components=1 \
  "alertmanager-${AM_VERSION}.linux-${ARCH}/amtool"
install -m 0755 "${TMP_DIR}/amtool" "${TOOLS_DIR}/amtool"

printf 'OK: %s/promtool y %s/amtool\n' "${TOOLS_DIR}" "${TOOLS_DIR}"
"${TOOLS_DIR}/promtool" --version | head -1
"${TOOLS_DIR}/amtool" --version | head -1
