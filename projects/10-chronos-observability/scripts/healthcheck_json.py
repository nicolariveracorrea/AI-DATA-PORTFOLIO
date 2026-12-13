#!/usr/bin/env python3
"""Helper JSON/TSV para scripts/etl_healthcheck.sh.

La lógica de negocio (frescura, SLA, colas) vive en Bash. Este helper solo
normaliza JSON, valida tipos y renderiza el estado agregado con escapes
correctos. No escribe archivos: imprime en stdout.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
ALLOWED_STATUSES = {"success", "failed", "running"}


class InputError(ValueError):
    """Entrada inválida con mensaje apto para logs."""


def clean_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{field}_requerido")
    text = value.strip()
    if any(char in text for char in "\t\r\n"):
        raise InputError(f"{field}_con_caracteres_de_control")
    return text


def optional_text(value: Any, field: str) -> str:
    if value is None or value == "":
        return ""
    return clean_text(value, field)


def as_bool(value: Any, field: str, default: bool | None = None) -> bool:
    if value is None:
        if default is None:
            raise InputError(f"{field}_requerido")
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "yes", "1", "on"}:
            return True
        if normalized in {"false", "no", "0", "off"}:
            return False
    raise InputError(f"{field}_invalido")


def as_number(
    value: Any,
    field: str,
    *,
    minimum: float | None = 0.0,
    required: bool = True,
    default: float = 0.0,
) -> float:
    if value is None:
        if not required:
            return default
        raise InputError(f"{field}_requerido")
    if isinstance(value, bool):
        raise InputError(f"{field}_invalido")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise InputError(f"{field}_invalido") from exc
    if not math.isfinite(number):
        raise InputError(f"{field}_invalido")
    if minimum is not None and number < minimum:
        raise InputError(f"{field}_fuera_de_rango")
    return number


def parse_timestamp(value: Any, field: str) -> int:
    """Acepta epoch numérico o ISO-8601 (Z o +00:00)."""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise InputError(f"{field}_invalido")
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        text = value.strip()
        try:
            number = float(text)
        except ValueError:
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError as exc:
                raise InputError(f"{field}_invalido") from exc
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            number = parsed.timestamp()
    else:
        raise InputError(f"{field}_invalido")
    if not math.isfinite(number) or number < 0:
        raise InputError(f"{field}_invalido")
    return int(number)


def load_json(path: str) -> Any:
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise InputError("archivo_no_existe") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError("archivo_ilegible") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError("json_invalido") from exc


def load_object(path: str) -> dict[str, Any]:
    document = load_json(path)
    if not isinstance(document, dict):
        raise InputError("json_no_es_objeto")
    return document


def schema_version_ok(document: dict[str, Any]) -> None:
    if document.get("schema_version") != 1:
        raise InputError("schema_version_no_soportada")


def emit_row(fields: list[Any]) -> None:
    print("\t".join(str(field) for field in fields))


def number_field(document: dict[str, Any], field: str, default: float = 0.0) -> float:
    return as_number(document.get(field), field, required=False, default=default)


def command_config_jobs(path: str) -> None:
    document = load_object(path)
    schema_version_ok(document)
    jobs = document.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        raise InputError("jobs_debe_ser_lista_no_vacia")
    seen: set[str] = set()
    for index, job in enumerate(jobs):
        if not isinstance(job, dict):
            raise InputError(f"job_{index}_no_es_objeto")
        name = clean_text(job.get("name"), f"job_{index}_name")
        if not NAME_RE.match(name):
            raise InputError(f"job_{index}_name_invalido")
        if name in seen:
            raise InputError(f"job_duplicado_{name}")
        seen.add(name)
        state_file = clean_text(job.get("state_file"), f"job_{index}_state_file")
        if state_file == "-":
            raise InputError(f"job_{index}_state_file_invalido")
        source_file = optional_text(job.get("source_file"), f"job_{index}_source_file")
        if source_file == "-":
            raise InputError(f"job_{index}_source_file_invalido")
        critical = as_bool(job.get("critical"), f"job_{index}_critical", True)
        freshness_sla = as_number(
            job.get("freshness_sla_seconds"),
            f"job_{index}_freshness_sla_seconds",
            minimum=1,
        )
        expected_interval = as_number(
            job.get("expected_interval_seconds"),
            f"job_{index}_expected_interval_seconds",
            minimum=1,
        )
        source_max_age = as_number(
            job.get("source_max_age_seconds"),
            f"job_{index}_source_max_age_seconds",
            minimum=0,
            required=False,
            default=0,
        )
        emit_row(
            [
                name,
                1 if critical else 0,
                state_file,
                source_file or "-",
                int(freshness_sla),
                int(expected_interval),
                int(source_max_age),
            ]
        )


def command_config_queues(path: str) -> None:
    document = load_object(path)
    schema_version_ok(document)
    queues = document.get("queues", [])
    if queues is None:
        queues = []
    if not isinstance(queues, list):
        raise InputError("queues_debe_ser_lista")
    seen: set[str] = set()
    for index, queue in enumerate(queues):
        if not isinstance(queue, dict):
            raise InputError(f"queue_{index}_no_es_objeto")
        name = clean_text(queue.get("name"), f"queue_{index}_name")
        if not NAME_RE.match(name):
            raise InputError(f"queue_{index}_name_invalido")
        if name in seen:
            raise InputError(f"queue_duplicada_{name}")
        seen.add(name)
        queue_path = clean_text(queue.get("path"), f"queue_{index}_path")
        max_age = as_number(
            queue.get("max_age_seconds"),
            f"queue_{index}_max_age_seconds",
            minimum=1,
        )
        critical = as_bool(queue.get("critical"), f"queue_{index}_critical", False)
        emit_row([name, queue_path, int(max_age), 1 if critical else 0])


def invalid_state(reason: str) -> None:
    reason = reason.replace("\t", "_").replace("\n", "_").replace("\r", "_")
    emit_row([0, "unknown", 0, 0, 0, 0, 0, 0, reason])


def command_state_fields(path: str) -> None:
    try:
        document = load_object(path)
        status = clean_text(document.get("status"), "status").lower()
        if status not in ALLOWED_STATUSES:
            raise InputError("status_no_soportado")
        last_success = parse_timestamp(
            document.get("last_success_timestamp"), "last_success_timestamp"
        )
        last_run = parse_timestamp(
            document.get("last_run_timestamp"), "last_run_timestamp"
        )
        duration = number_field(document, "duration_seconds")
        rows = int(number_field(document, "rows_processed"))
        rows_total = int(number_field(document, "rows_processed_total"))
        failures = int(number_field(document, "failures_total"))
    except InputError as exc:
        invalid_state(str(exc))
        return
    emit_row(
        [
            1,
            status,
            last_success,
            last_run,
            duration,
            rows,
            rows_total,
            failures,
            "",
        ]
    )


def read_tsv(path: str, expected_fields: int) -> list[list[str]]:
    rows: list[list[str]] = []
    try:
        with Path(path).open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle, delimiter="\t")
            for line_number, row in enumerate(reader, start=1):
                if not row or (len(row) == 1 and not row[0].strip()):
                    continue
                if len(row) != expected_fields:
                    raise InputError(
                        f"tsv_{line_number}_tiene_{len(row)}_campos_esperados_{expected_fields}"
                    )
                rows.append(row)
    except FileNotFoundError as exc:
        raise InputError("tsv_no_existe") from exc
    except OSError as exc:
        raise InputError("tsv_ilegible") from exc
    return rows


def bool_field(value: str) -> bool:
    if value in {"1", "true", "True"}:
        return True
    if value in {"0", "false", "False", ""}:
        return False
    raise InputError(f"booleano_invalido_{value}")


def int_field(value: str, field: str, minimum: float = 0) -> int:
    return int(as_number(value, field, minimum=minimum))


def float_field(value: str, field: str) -> float:
    return as_number(value, field, minimum=0)


def command_render(args: argparse.Namespace) -> None:
    job_rows = read_tsv(args.jobs_tsv, 19)
    queue_rows = read_tsv(args.queues_tsv, 8)
    jobs: list[dict[str, Any]] = []
    for row in job_rows:
        (
            name,
            status,
            healthy,
            critical,
            state_valid,
            last_status,
            last_success,
            last_run,
            duration,
            rows_processed,
            rows_total,
            failures,
            expected,
            sla,
            freshness,
            source_file,
            source_present,
            source_age,
            message,
        ) = row
        if not NAME_RE.match(name):
            raise InputError(f"job_name_invalido_en_tsv_{name}")
        freshness_value = int_field(freshness, "freshness", minimum=-1)
        source_present_value = source_present
        if source_present_value not in {"0", "1", "-1"}:
            raise InputError(f"source_present_invalido_{source_present_value}")
        source_age_value = int_field(source_age, "source_age", minimum=-1)
        jobs.append(
            {
                "name": name,
                "status": status,
                "healthy": bool_field(healthy),
                "critical": bool_field(critical),
                "state_valid": bool_field(state_valid),
                "last_status": last_status,
                "last_success_timestamp": int_field(
                    last_success, "last_success_timestamp"
                ),
                "last_run_timestamp": int_field(last_run, "last_run_timestamp"),
                "duration_seconds": float_field(duration, "duration"),
                "rows_processed": int_field(rows_processed, "rows"),
                "rows_processed_total": int_field(rows_total, "rows_total"),
                "failures_total": int_field(failures, "failures"),
                "expected_interval_seconds": int_field(expected, "expected"),
                "freshness_sla_seconds": int_field(sla, "sla"),
                "freshness_seconds": None
                if freshness_value < 0
                else freshness_value,
                "source_file": "" if source_file == "-" else source_file,
                "source_present": None
                if source_present_value == "-1"
                else source_present_value == "1",
                "source_age_seconds": None
                if source_age_value < 0
                else source_age_value,
                "message": message,
            }
        )

    queues: list[dict[str, Any]] = []
    for row in queue_rows:
        name, queue_path, present, depth, oldest, max_age, lagging, message = row
        if not NAME_RE.match(name):
            raise InputError(f"queue_name_invalido_en_tsv_{name}")
        oldest_value = int_field(oldest, "oldest", minimum=-1)
        queues.append(
            {
                "name": name,
                "path": queue_path,
                "present": bool_field(present),
                "depth": int_field(depth, "depth"),
                "oldest_item_age_seconds": None if oldest_value < 0 else oldest_value,
                "max_age_seconds": int_field(max_age, "max_age"),
                "lagging": bool_field(lagging),
                "message": message,
            }
        )

    healthy = sum(1 for job in jobs if job["healthy"])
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
    generated_at = int(args.generated_at)
    document = {
        "schema_version": 1,
        "generated_at": generated_at,
        "generated_at_iso": datetime.fromtimestamp(
            generated_at, tz=timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": args.mode,
        "generator": {
            "name": "etl_healthcheck.sh",
            "version": args.version,
            "host": args.host,
            "duration_ms": int(args.duration_ms),
            "exit_code": int(args.exit_code),
            "config": args.config,
        },
        "summary": {
            "jobs_total": len(jobs),
            "healthy": healthy,
            "unhealthy": len(jobs) - healthy,
            "critical_unhealthy": sum(
                1 for job in jobs if job["critical"] and not job["healthy"]
            ),
            "stale": stale,
            "failing": failing,
            "queues_total": len(queues),
            "queues_lagging": sum(1 for queue in queues if queue["lagging"]),
        },
        "jobs": jobs,
        "queues": queues,
    }
    print(json.dumps(document, ensure_ascii=False, indent=2) + "\n", end="")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Helper JSON/TSV del healthcheck CHRONOS"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    jobs = subparsers.add_parser("config-jobs", help="emite jobs de config como TSV")
    jobs.add_argument("config")
    jobs.set_defaults(func=lambda args: command_config_jobs(args.config))

    queues = subparsers.add_parser(
        "config-queues", help="emite colas de config como TSV"
    )
    queues.add_argument("config")
    queues.set_defaults(func=lambda args: command_config_queues(args.config))

    state = subparsers.add_parser(
        "state-fields", help="normaliza el estado individual de un job"
    )
    state.add_argument("state_file")
    state.set_defaults(func=lambda args: command_state_fields(args.state_file))

    render = subparsers.add_parser("render", help="renderiza el JSON agregado")
    render.add_argument("--generated-at", required=True)
    render.add_argument("--mode", choices=["apply", "dry-run"], required=True)
    render.add_argument("--duration-ms", required=True)
    render.add_argument("--host", required=True)
    render.add_argument("--config", required=True)
    render.add_argument("--version", required=True)
    render.add_argument("--exit-code", required=True)
    render.add_argument("--jobs-tsv", required=True)
    render.add_argument("--queues-tsv", required=True)
    render.set_defaults(func=command_render)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except InputError as exc:
        print(f"healthcheck_json: {exc}", file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print(f"healthcheck_json: error inesperado: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
