#!/usr/bin/env python3
"""CHRONOS exporter.

Expone métricas Prometheus del host y del estado ETL agregado por
``scripts/etl_healthcheck.sh``. Solo usa la biblioteca estándar de Python.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import socket
import sys
import threading
import time
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import FrameType
from typing import Any

VERSION = "1.0.0"
DEFAULT_PORT = 19100
DEFAULT_STATE_FILE = "/var/lib/chronos/etl_state.json"
DEFAULT_STATE_MAX_AGE = 300
DEFAULT_STATE_MAX_BYTES = 2 * 1024 * 1024
MAX_REQUEST_BODY = 1024
VALID_LAST_STATUSES = {"success", "failed", "running", "unknown"}


def env_int(name: str, default: int) -> int:
    """Lee un entero de entorno con fallback seguro."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"{name} debe ser un entero, recibido: {raw!r}") from exc


def escape_label(value: Any) -> str:
    """Escapa un valor de label según el formato de exposición de Prometheus."""
    text = str(value)
    return text.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def format_number(value: Any) -> str | None:
    """Devuelve un float válido para el text format, o None si no es finito."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if number == int(number) and abs(number) < 1e15:
        return str(int(number))
    return repr(number)


def as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return default


def optional_number(value: Any) -> float | None:
    """Convierte un valor opcional a float finito; None si no aplica."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def required_number(value: Any, field: str) -> float:
    number = optional_number(value)
    if number is None:
        raise ValueError(f"{field} no es numérico")
    return number


@dataclass(frozen=True)
class Snapshot:
    valid: bool
    reason: str
    generated_at: float | None = None
    age: float | None = None
    state: dict[str, Any] | None = None


def normalize_queues(raw_queues: Any) -> list[dict[str, Any]]:
    if raw_queues is None:
        return []
    if not isinstance(raw_queues, list):
        raise ValueError("queues debe ser una lista")
    queues: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw_queues:
        if not isinstance(entry, dict):
            raise ValueError("cada queue debe ser un objeto")
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("queue sin name")
        if name in seen:
            raise ValueError(f"queue duplicada: {name}")
        seen.add(name)
        queues.append(
            {
                "name": name,
                "present": as_bool(entry.get("present"), False),
                "depth": max(0.0, optional_number(entry.get("depth")) or 0.0),
                "oldest_item_age_seconds": optional_number(
                    entry.get("oldest_item_age_seconds")
                ),
                "lagging": as_bool(entry.get("lagging"), False),
            }
        )
    return queues


def normalize_jobs(raw_jobs: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_jobs, list):
        raise ValueError("jobs debe ser una lista")
    jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw_jobs:
        if not isinstance(entry, dict):
            raise ValueError("cada job debe ser un objeto")
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("job sin name")
        if name in seen:
            raise ValueError(f"job duplicado: {name}")
        seen.add(name)
        last_status = str(entry.get("last_status", "unknown")).lower()
        if last_status not in VALID_LAST_STATUSES:
            last_status = "unknown"
        source_file = entry.get("source_file")
        if not isinstance(source_file, str):
            source_file = ""
        source_present = entry.get("source_present")
        source_age = optional_number(entry.get("source_age_seconds"))
        jobs.append(
            {
                "name": name,
                "status": str(entry.get("status", "unknown")),
                "healthy": as_bool(entry.get("healthy"), False),
                "state_valid": as_bool(entry.get("state_valid"), False),
                "critical": as_bool(entry.get("critical"), True),
                "last_status": last_status,
                "last_success_timestamp": max(
                    0.0, optional_number(entry.get("last_success_timestamp")) or 0.0
                ),
                "last_run_timestamp": max(
                    0.0, optional_number(entry.get("last_run_timestamp")) or 0.0
                ),
                "duration_seconds": max(
                    0.0, optional_number(entry.get("duration_seconds")) or 0.0
                ),
                "rows_processed": max(
                    0.0, optional_number(entry.get("rows_processed")) or 0.0
                ),
                "rows_processed_total": max(
                    0.0, optional_number(entry.get("rows_processed_total")) or 0.0
                ),
                "failures_total": max(
                    0.0, optional_number(entry.get("failures_total")) or 0.0
                ),
                "expected_interval_seconds": max(
                    0.0, optional_number(entry.get("expected_interval_seconds")) or 0.0
                ),
                "freshness_sla_seconds": max(
                    0.0, optional_number(entry.get("freshness_sla_seconds")) or 0.0
                ),
                "source_file": source_file,
                "source_present": (
                    as_bool(source_present, False)
                    if source_present is not None
                    else None
                ),
                "source_age_seconds": source_age,
            }
        )
    return jobs


class StateStore:
    """Lee y valida el JSON agregado generado por el healthcheck."""

    def __init__(self, path: Path, max_age_seconds: int) -> None:
        self.path = path
        self.max_age_seconds = max_age_seconds

    def read(self, now: float) -> Snapshot:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return Snapshot(False, "state_file_missing")
        except OSError:
            return Snapshot(False, "state_file_unreadable")
        if stat.st_size > DEFAULT_STATE_MAX_BYTES:
            return Snapshot(False, "state_file_too_large")
        try:
            raw = self.path.read_text(encoding="utf-8")
            document = json.loads(raw)
        except (OSError, UnicodeDecodeError):
            return Snapshot(False, "state_file_unreadable")
        except json.JSONDecodeError:
            return Snapshot(False, "state_file_invalid_json")
        try:
            if not isinstance(document, dict):
                raise ValueError("el estado debe ser un objeto")
            if document.get("schema_version") != 1:
                raise ValueError("schema_version no soportada")
            generated_at = required_number(document.get("generated_at"), "generated_at")
            jobs = normalize_jobs(document.get("jobs"))
            queues = normalize_queues(document.get("queues"))
            generator = document.get("generator")
            if not isinstance(generator, dict):
                generator = {}
        except ValueError as exc:
            return Snapshot(False, f"state_schema_invalid: {exc}")
        age = max(0.0, now - generated_at)
        state = {
            "generated_at": generated_at,
            "age": age,
            "generator": generator,
            "jobs": jobs,
            "queues": queues,
        }
        return Snapshot(True, "ok", generated_at, age, state)


class MetricsWriter:
    """Acumula familias en el formato de texto de Prometheus."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def family(
        self,
        name: str,
        help_text: str,
        metric_type: str,
        samples: list[tuple[dict[str, str], Any]],
    ) -> None:
        rendered: list[str] = []
        for labels, value in samples:
            number = format_number(value)
            if number is None:
                continue
            if labels:
                label_text = ",".join(
                    f'{key}="{escape_label(labels[key])}"' for key in sorted(labels)
                )
                rendered.append(f"{name}{{{label_text}}} {number}")
            else:
                rendered.append(f"{name} {number}")
        if not rendered:
            return
        self.lines.append(f"# HELP {name} {help_text}")
        self.lines.append(f"# TYPE {name} {metric_type}")
        self.lines.extend(rendered)

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


class HostCollector:
    """Métricas de host desde /proc y statvfs (sin dependencias externas)."""

    def __init__(self, proc_path: Path, disk_path: Path) -> None:
        self.proc_path = proc_path
        self.disk_path = disk_path
        self._lock = threading.Lock()
        self._previous_cpu: tuple[int, int] | None = self._read_cpu()
        self._errors: dict[str, int] = {}

    def _error(self, collector: str) -> None:
        with self._lock:
            self._errors[collector] = self._errors.get(collector, 0) + 1

    def error_snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._errors)

    def _read_cpu(self) -> tuple[int, int] | None:
        try:
            for line in (self.proc_path / "stat").read_text(encoding="utf-8").splitlines():
                if line.startswith("cpu "):
                    fields = [int(part) for part in line.split()[1:]]
                    if not fields:
                        return None
                    total = sum(fields)
                    idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
                    return total, idle
        except (OSError, ValueError):
            self._error("cpu")
        return None

    def _cpu_usage(self) -> float | None:
        current = self._read_cpu()
        if current is None:
            return None
        with self._lock:
            previous = self._previous_cpu
            self._previous_cpu = current
        if previous is None:
            return 0.0
        total_delta = current[0] - previous[0]
        idle_delta = current[1] - previous[1]
        if total_delta <= 0:
            return 0.0
        usage = 100.0 * (total_delta - idle_delta) / total_delta
        return min(100.0, max(0.0, usage))

    def _load(self) -> tuple[float, float, float] | None:
        try:
            parts = (self.proc_path / "loadavg").read_text(encoding="utf-8").split()
            return float(parts[0]), float(parts[1]), float(parts[2])
        except (OSError, ValueError, IndexError):
            self._error("load")
            return None

    def _memory(self) -> dict[str, float] | None:
        values: dict[str, float] = {}
        try:
            for line in (self.proc_path / "meminfo").read_text(encoding="utf-8").splitlines():
                key, _, rest = line.partition(":")
                if not rest:
                    continue
                amount = rest.strip().split()
                if amount:
                    values[key] = float(amount[0]) * 1024.0
        except (OSError, ValueError):
            self._error("memory")
            return None
        total = values.get("MemTotal")
        available = values.get("MemAvailable")
        if available is None:
            available = (
                values.get("MemFree", 0.0)
                + values.get("Buffers", 0.0)
                + values.get("Cached", 0.0)
            )
        if not total or total <= 0:
            self._error("memory")
            return None
        available = min(total, max(0.0, available or 0.0))
        used = total - available
        return {
            "total": total,
            "available": available,
            "used": used,
            "usage_percent": 100.0 * used / total,
        }

    def _uptime(self) -> float | None:
        try:
            return float((self.proc_path / "uptime").read_text(encoding="utf-8").split()[0])
        except (OSError, ValueError, IndexError):
            self._error("uptime")
            return None

    def _disk(self) -> dict[str, float] | None:
        try:
            stats = os.statvfs(self.disk_path)
        except OSError:
            self._error("disk")
            return None
        total = float(stats.f_blocks * stats.f_frsize)
        free = float(stats.f_bfree * stats.f_frsize)
        available = float(stats.f_bavail * stats.f_frsize)
        if total <= 0:
            self._error("disk")
            return None
        used = max(0.0, total - free)
        inodes_total = float(stats.f_files)
        inodes_free = float(stats.f_ffree)
        inode_usage = (
            100.0 * (inodes_total - inodes_free) / inodes_total
            if inodes_total > 0
            else 0.0
        )
        return {
            "total": total,
            "free": free,
            "available": available,
            "used": used,
            "usage_percent": 100.0 * used / total,
            "inode_usage_percent": min(100.0, max(0.0, inode_usage)),
        }

    def collect(self, writer: MetricsWriter) -> None:
        cpu_usage = self._cpu_usage()
        if cpu_usage is not None:
            writer.family(
                "chronos_host_cpu_usage_percent",
                "Uso de CPU del host desde el último scrape.",
                "gauge",
                [({}, cpu_usage)],
            )
        try:
            cores = os.cpu_count() or 0
        except OSError:
            cores = 0
        if cores:
            writer.family(
                "chronos_host_cpu_cores",
                "Número de CPUs visibles para el exporter.",
                "gauge",
                [({}, cores)],
            )
        load = self._load()
        if load:
            writer.family(
                "chronos_host_load",
                "Load average del host (1, 5 y 15 minutos).",
                "gauge",
                [
                    ({"window": "1m"}, load[0]),
                    ({"window": "5m"}, load[1]),
                    ({"window": "15m"}, load[2]),
                ],
            )
        memory = self._memory()
        if memory:
            writer.family(
                "chronos_host_memory_total_bytes",
                "Memoria total del host.",
                "gauge",
                [({}, memory["total"])],
            )
            writer.family(
                "chronos_host_memory_available_bytes",
                "Memoria disponible del host.",
                "gauge",
                [({}, memory["available"])],
            )
            writer.family(
                "chronos_host_memory_used_bytes",
                "Memoria usada del host.",
                "gauge",
                [({}, memory["used"])],
            )
            writer.family(
                "chronos_host_memory_usage_percent",
                "Porcentaje de memoria usada del host.",
                "gauge",
                [({}, memory["usage_percent"])],
            )
        disk = self._disk()
        if disk:
            disk_labels = {"path": str(self.disk_path)}
            writer.family(
                "chronos_host_disk_total_bytes",
                "Capacidad total del filesystem monitoreado.",
                "gauge",
                [(disk_labels, disk["total"])],
            )
            writer.family(
                "chronos_host_disk_available_bytes",
                "Bytes disponibles para usuarios no root en el filesystem.",
                "gauge",
                [(disk_labels, disk["available"])],
            )
            writer.family(
                "chronos_host_disk_used_bytes",
                "Bytes usados en el filesystem.",
                "gauge",
                [(disk_labels, disk["used"])],
            )
            writer.family(
                "chronos_host_disk_usage_percent",
                "Porcentaje de uso del filesystem monitoreado.",
                "gauge",
                [(disk_labels, disk["usage_percent"])],
            )
            writer.family(
                "chronos_host_disk_inodes_usage_percent",
                "Porcentaje de inodos usados en el filesystem.",
                "gauge",
                [(disk_labels, disk["inode_usage_percent"])],
            )
        uptime = self._uptime()
        if uptime is not None:
            writer.family(
                "chronos_host_uptime_seconds",
                "Uptime del host en segundos.",
                "gauge",
                [({}, uptime)],
            )
        writer.family(
            "chronos_host_info",
            "Información estática del host monitoreado.",
            "gauge",
            [
                (
                    {
                        "hostname": os.environ.get("CHRONOS_HOSTNAME")
                        or socket.gethostname(),
                        "platform": sys.platform,
                    },
                    1,
                )
            ],
        )
        for collector, count in self.error_snapshot().items():
            writer.family(
                "chronos_exporter_host_errors_total",
                "Errores acumulados recolectando métricas de host.",
                "counter",
                [({"collector": collector}, count)],
            )


class Exporter:
    """Orquesta estado ETL, host y métricas internas."""

    def __init__(
        self,
        state_file: Path,
        disk_path: Path,
        proc_path: Path,
        state_max_age: int = DEFAULT_STATE_MAX_AGE,
        started_at: float | None = None,
    ) -> None:
        self.store = StateStore(state_file, state_max_age)
        self.host = HostCollector(proc_path, disk_path)
        self.state_max_age = state_max_age
        self.started_at = started_at if started_at is not None else time.time()
        self._lock = threading.Lock()
        self._state_errors = 0
        self._scrapes = 0

    def read_state(self, now: float) -> Snapshot:
        snapshot = self.store.read(now)
        if not snapshot.valid:
            with self._lock:
                self._state_errors += 1
        return snapshot

    def readiness(self, now: float | None = None) -> tuple[bool, dict[str, Any]]:
        current = now if now is not None else time.time()
        snapshot = self.read_state(current)
        if not snapshot.valid:
            return False, {
                "status": "not_ready",
                "version": VERSION,
                "checks": {
                    "state": {"status": "fail", "reason": snapshot.reason}
                },
            }
        assert snapshot.age is not None
        age = snapshot.age
        ready = age <= self.state_max_age
        return ready, {
            "status": "ready" if ready else "not_ready",
            "version": VERSION,
            "checks": {
                "state": {
                    "status": "ok" if ready else "fail",
                    "reason": "ok" if ready else "state_too_old",
                    "age_seconds": round(age, 3),
                    "max_age_seconds": self.state_max_age,
                }
            },
        }

    def _add_etl(
        self, writer: MetricsWriter, snapshot: Snapshot, now: float
    ) -> None:
        writer.family(
            "chronos_etl_state_valid",
            "1 si el JSON de estado ETL se pudo leer y validar.",
            "gauge",
            [({}, 1 if snapshot.valid else 0)],
        )
        if not snapshot.valid or not snapshot.state:
            return
        state = snapshot.state
        generated_at = float(state["generated_at"])
        age = float(state["age"])
        generator = state.get("generator") or {}
        writer.family(
            "chronos_healthcheck_last_run_timestamp_seconds",
            "Timestamp Unix de la última ejecución del healthcheck.",
            "gauge",
            [({}, generated_at)],
        )
        writer.family(
            "chronos_healthcheck_age_seconds",
            "Antigüedad del estado ETL generado por el healthcheck.",
            "gauge",
            [({}, age)],
        )
        writer.family(
            "chronos_healthcheck_duration_seconds",
            "Duración del healthcheck en segundos.",
            "gauge",
            [
                (
                    {},
                    max(0.0, optional_number(generator.get("duration_ms")) or 0.0)
                    / 1000.0,
                )
            ],
        )
        writer.family(
            "chronos_healthcheck_exit_code",
            "Exit code reportado por el healthcheck (0/1/2).",
            "gauge",
            [({}, optional_number(generator.get("exit_code")) or 0.0)],
        )

        jobs = state["jobs"]
        healthy = sum(1 for job in jobs if job["healthy"])
        unhealthy = len(jobs) - healthy
        critical_unhealthy = sum(
            1 for job in jobs if job["critical"] and not job["healthy"]
        )
        stale = sum(1 for job in jobs if job["status"] == "stale")
        failing = sum(
            1
            for job in jobs
            if job["status"]
            in {
                "failed",
                "missing",
                "invalid",
                "never_succeeded",
                "source_missing",
                "source_stale",
                "stuck",
            }
        )
        writer.family(
            "chronos_etl_jobs_total",
            "Cantidad de jobs ETL configurados.",
            "gauge",
            [({}, len(jobs))],
        )
        writer.family(
            "chronos_etl_jobs_healthy",
            "Jobs ETL saludables (frescos, exitosos y con fuente disponible).",
            "gauge",
            [({}, healthy)],
        )
        writer.family(
            "chronos_etl_jobs_unhealthy",
            "Jobs ETL no saludables.",
            "gauge",
            [({}, unhealthy)],
        )
        writer.family(
            "chronos_etl_jobs_critical_unhealthy",
            "Jobs ETL críticos no saludables.",
            "gauge",
            [({}, critical_unhealthy)],
        )
        writer.family(
            "chronos_etl_jobs_stale",
            "Jobs ETL con frescura fuera de SLA.",
            "gauge",
            [({}, stale)],
        )
        writer.family(
            "chronos_etl_jobs_failing",
            "Jobs ETL en estado de fallo, inválido o sin fuente.",
            "gauge",
            [({}, failing)],
        )

        for job in jobs:
            labels = {"etl_job": job["name"]}
            writer.family(
                "chronos_etl_job_healthy",
                "1 si el job está saludable según el healthcheck.",
                "gauge",
                [(labels, 1 if job["healthy"] else 0)],
            )
            writer.family(
                "chronos_etl_job_success",
                "1 si la última ejecución terminó con estado success.",
                "gauge",
                [(labels, 1 if job["last_status"] == "success" else 0)],
            )
            writer.family(
                "chronos_etl_job_state_valid",
                "1 si el archivo de estado individual del job es válido.",
                "gauge",
                [(labels, 1 if job["state_valid"] else 0)],
            )
            writer.family(
                "chronos_etl_job_critical",
                "1 si el job está marcado como crítico.",
                "gauge",
                [(labels, 1 if job["critical"] else 0)],
            )
            last_success = float(job["last_success_timestamp"])
            freshness = now - last_success if last_success > 0 else now
            writer.family(
                "chronos_etl_last_success_timestamp_seconds",
                "Timestamp Unix del último éxito del job (0 si nunca).",
                "gauge",
                [(labels, last_success)],
            )
            writer.family(
                "chronos_etl_last_run_timestamp_seconds",
                "Timestamp Unix de la última ejecución conocida.",
                "gauge",
                [(labels, job["last_run_timestamp"])],
            )
            writer.family(
                "chronos_etl_freshness_seconds",
                "Segundos desde el último éxito del job, calculados en el scrape.",
                "gauge",
                [(labels, freshness)],
            )
            writer.family(
                "chronos_etl_freshness_sla_seconds",
                "SLA de frescura configurado para el job.",
                "gauge",
                [(labels, job["freshness_sla_seconds"])],
            )
            writer.family(
                "chronos_etl_expected_interval_seconds",
                "Intervalo esperado entre ejecuciones del job.",
                "gauge",
                [(labels, job["expected_interval_seconds"])],
            )
            writer.family(
                "chronos_etl_last_run_duration_seconds",
                "Duración de la última ejecución del job.",
                "gauge",
                [(labels, job["duration_seconds"])],
            )
            writer.family(
                "chronos_etl_rows_processed_last_run",
                "Filas procesadas en la última ejecución.",
                "gauge",
                [(labels, job["rows_processed"])],
            )
            writer.family(
                "chronos_etl_rows_processed_total",
                "Filas procesadas acumuladas según el estado del job.",
                "counter",
                [(labels, job["rows_processed_total"])],
            )
            writer.family(
                "chronos_etl_failures_total",
                "Fallos acumulados del job según su estado.",
                "counter",
                [(labels, job["failures_total"])],
            )
            if job["source_file"]:
                writer.family(
                    "chronos_etl_source_file_present",
                    "1 si el archivo fuente configurado existe.",
                    "gauge",
                    [
                        (
                            labels,
                            1 if job["source_present"] else 0,
                        )
                    ],
                )
                age_value = job["source_age_seconds"]
                if job["source_present"] and age_value is not None:
                    writer.family(
                        "chronos_etl_source_file_age_seconds",
                        "Antigüedad del archivo fuente en segundos.",
                        "gauge",
                        [(labels, max(0.0, age_value))],
                    )

        queues = state["queues"]
        for queue in queues:
            labels = {"queue": queue["name"]}
            writer.family(
                "chronos_queue_present",
                "1 si el directorio/lugar de la cola existe.",
                "gauge",
                [(labels, 1 if queue["present"] else 0)],
            )
            writer.family(
                "chronos_queue_depth",
                "Número de elementos pendientes en la cola.",
                "gauge",
                [(labels, queue["depth"])],
            )
            if queue["oldest_item_age_seconds"] is not None:
                writer.family(
                    "chronos_queue_oldest_item_age_seconds",
                    "Antigüedad del elemento más viejo de la cola.",
                    "gauge",
                    [(labels, max(0.0, queue["oldest_item_age_seconds"]))],
                )
            writer.family(
                "chronos_queue_lagging",
                "1 si la cola supera su antigüedad máxima permitida.",
                "gauge",
                [(labels, 1 if queue["lagging"] else 0)],
            )

    def render(self, now: float | None = None) -> str:
        current = now if now is not None else time.time()
        snapshot = self.read_state(current)
        with self._lock:
            self._scrapes += 1
            scrapes = self._scrapes
            state_errors = self._state_errors
        writer = MetricsWriter()
        writer.family(
            "chronos_exporter_build_info",
            "Información de build del exporter.",
            "gauge",
            [({"version": VERSION}, 1)],
        )
        writer.family(
            "chronos_exporter_uptime_seconds",
            "Uptime del proceso exporter en segundos.",
            "gauge",
            [({}, max(0.0, current - self.started_at))],
        )
        writer.family(
            "chronos_exporter_scrapes_total",
            "Cantidad de scrapes servidos por el exporter.",
            "counter",
            [({}, scrapes)],
        )
        writer.family(
            "chronos_exporter_state_errors_total",
            "Lecturas inválidas del estado ETL desde el arranque.",
            "counter",
            [({}, state_errors)],
        )
        self.host.collect(writer)
        self._add_etl(writer, snapshot, current)
        return writer.text()


class ExporterHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    exporter: Exporter


class MetricsHandler(BaseHTTPRequestHandler):
    server_version = f"chronos-exporter/{VERSION}"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    timeout = 10

    @property
    def exporter(self) -> Exporter:
        return self.server.exporter  # type: ignore[attr-defined]

    def _send(
        self,
        status: HTTPStatus,
        body: bytes,
        content_type: str,
        head_only: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _send_json(
        self, status: HTTPStatus, payload: dict[str, Any], head_only: bool = False
    ) -> None:
        body = (json.dumps(payload, sort_keys=True) + "\n").encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", head_only)

    def _reject_body(self) -> bool:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError:
            length = -1
        if length > MAX_REQUEST_BODY:
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"status": "error", "reason": "request_body_too_large"},
            )
            return True
        if length > 0:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"status": "error", "reason": "request_body_not_allowed"},
            )
            return True
        return False

    def _handle(self, head_only: bool = False) -> None:
        if self._reject_body():
            return
        path = self.path.split("?", 1)[0]
        if path == "/metrics":
            body = self.exporter.render().encode("utf-8")
            self._send(
                HTTPStatus.OK,
                body,
                "text/plain; version=0.0.4; charset=utf-8",
                head_only,
            )
            return
        if path == "/healthz":
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "version": VERSION,
                    "uptime_seconds": round(
                        max(0.0, time.time() - self.exporter.started_at), 3
                    ),
                },
                head_only,
            )
            return
        if path == "/readyz":
            ready, payload = self.exporter.readiness()
            self._send_json(
                HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE,
                payload,
                head_only,
            )
            return
        if path == "/":
            self._send_json(
                HTTPStatus.OK,
                {
                    "service": "chronos-exporter",
                    "version": VERSION,
                    "endpoints": ["/metrics", "/healthz", "/readyz"],
                },
                head_only,
            )
            return
        self._send_json(
            HTTPStatus.NOT_FOUND, {"status": "error", "reason": "not_found"}, head_only
        )

    def do_GET(self) -> None:  # noqa: N802
        self._handle()

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(head_only=True)

    def _method_not_allowed(self) -> None:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError:
            length = 0
        if 0 < length <= MAX_REQUEST_BODY:
            self.rfile.read(length)
        self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_PUT(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802
        self._method_not_allowed()

    def log_message(self, format: str, *args: Any) -> None:
        """Silencia logs de acceso para evitar ruido en cada scrape."""
        return


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Exporter Prometheus de CHRONOS")
    parser.add_argument(
        "--listen-address",
        default=os.environ.get("CHRONOS_LISTEN_ADDRESS", "0.0.0.0"),
        help="Dirección de escucha (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=env_int("CHRONOS_PORT", DEFAULT_PORT),
        help=f"Puerto HTTP (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--state-file",
        default=os.environ.get("CHRONOS_STATE_FILE", DEFAULT_STATE_FILE),
        help="Ruta del JSON agregado por el healthcheck",
    )
    parser.add_argument(
        "--state-max-age",
        type=int,
        default=env_int("CHRONOS_STATE_MAX_AGE_SECONDS", DEFAULT_STATE_MAX_AGE),
        help="Edad máxima del estado para readiness (default: 300s)",
    )
    parser.add_argument(
        "--disk-path",
        default=os.environ.get("CHRONOS_DISK_PATH", "/"),
        help="Filesystem a monitorear (default: /)",
    )
    parser.add_argument(
        "--proc-path",
        default=os.environ.get("CHRONOS_PROC_PATH", "/proc"),
        help="Ruta de /proc a leer (default: /proc)",
    )
    parser.add_argument("--version", action="version", version=f"chronos-exporter {VERSION}")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port debe estar entre 1 y 65535")
    if args.state_max_age < 1:
        parser.error("--state-max-age debe ser mayor que 0")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    exporter = Exporter(
        state_file=Path(args.state_file),
        disk_path=Path(args.disk_path),
        proc_path=Path(args.proc_path),
        state_max_age=args.state_max_age,
    )
    server = ExporterHTTPServer((args.listen_address, args.port), MetricsHandler)
    server.exporter = exporter

    def _stop(_signum: int, _frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    print(
        f"chronos-exporter {VERSION} escuchando en {args.listen_address}:{args.port} "
        f"(state={args.state_file}, disk={args.disk_path})",
        file=sys.stderr,
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        print("chronos-exporter detenido", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
