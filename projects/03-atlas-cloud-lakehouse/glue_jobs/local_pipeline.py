"""Ejecutor local del pipeline puro ATLAS (sin Spark ni AWS).

Lee JSON Lines desde un directorio, aplica las transformaciones de
`atlas_core` y escribe capas bronze/silver/quarantine/gold en JSONL/CSV.
Es el fallback reproducible de `scripts/run_local.py` cuando no hay PySpark.
"""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from atlas_core import dataset_sha256, transform_records

GOLD_FIELDS: tuple[str, ...] = (
    "order_date",
    "category",
    "currency",
    "order_count",
    "units_sold",
    "gross_revenue_cents",
    "avg_order_value_cents",
)


def load_jsonl_directory(input_dir: Path | str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Carga todos los `.jsonl` ordenados por nombre.

    Devuelve (registros parseados, líneas malformadas, nombres de archivo).
    Las líneas vacías se ignoran. La metadata de origen se añade después de
    los campos del evento para que un evento no pueda falsificarla.
    """
    base = Path(input_dir)
    files = sorted(base.glob("*.jsonl"))
    if not files:
        raise FileNotFoundError(f"No hay archivos .jsonl en {base}")

    parsed: list[dict[str, Any]] = []
    malformed: list[dict[str, Any]] = []
    for path in files:
        with path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                text = line.strip()
                if not text:
                    continue
                try:
                    event = json.loads(text)
                except json.JSONDecodeError:
                    malformed.append(
                        {
                            "order_id": "",
                            "customer_id": "",
                            "order_ts": "",
                            "status": "",
                            "product_id": "",
                            "category": "",
                            "quantity": "",
                            "unit_price": "",
                            "currency": "",
                            "channel": "",
                            "updated_at": "",
                            "_source_file": path.name,
                            "_record_number": line_number,
                            "_raw_excerpt": text[:500],
                            "_errors": ["invalid_json"],
                        }
                    )
                    continue
                if not isinstance(event, dict):
                    malformed.append(
                        {
                            "order_id": "",
                            "customer_id": "",
                            "order_ts": "",
                            "status": "",
                            "product_id": "",
                            "category": "",
                            "quantity": "",
                            "unit_price": "",
                            "currency": "",
                            "channel": "",
                            "updated_at": "",
                            "_source_file": path.name,
                            "_record_number": line_number,
                            "_raw_excerpt": text[:500],
                            "_errors": ["json_not_object"],
                        }
                    )
                    continue
                parsed.append(
                    {
                        **event,
                        "_source_file": path.name,
                        "_record_number": line_number,
                    }
                )
    return parsed, malformed, [path.name for path in files]


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
            count += 1
    return count


def _write_csv(path: Path, rows: Iterable[Mapping[str, Any]], fieldnames: Sequence[str]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            count += 1
    return count


def run_local_pipeline(
    input_dir: Path | str,
    output_dir: Path | str,
    *,
    run_id: str = "local-demo",
    clean: bool = False,
    now: Any = None,
) -> dict[str, Any]:
    """Ejecuta el pipeline puro y escribe un bundle local verificable."""
    destination = Path(output_dir)
    if clean and destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)

    parsed, malformed, source_files = load_jsonl_directory(input_dir)
    result = transform_records(parsed, malformed=malformed, now=now)

    bronze_path = destination / "bronze" / "orders.jsonl"
    silver_path = destination / "silver" / "orders.jsonl"
    quarantine_path = destination / "quarantine" / "orders.jsonl"
    gold_jsonl_path = destination / "gold" / "daily_sales.jsonl"
    gold_csv_path = destination / "gold" / "daily_sales.csv"
    quality_path = destination / "quality" / "report.json"
    summary_path = destination / "summary.json"

    counts = {
        "bronze_rows": _write_jsonl(bronze_path, result["bronze"]),
        "silver_rows": _write_jsonl(silver_path, result["silver"]),
        "quarantine_rows": _write_jsonl(quarantine_path, result["quarantine"]),
        "gold_rows": _write_jsonl(gold_jsonl_path, result["gold"]),
    }
    _write_csv(gold_csv_path, result["gold"], GOLD_FIELDS)

    checks = result["quality"]
    checks_failed = sum(1 for check in checks if check["status"] == "FAIL")
    checks_warned = sum(1 for check in checks if check["status"] == "WARN")
    summary = {
        "run_id": run_id,
        "engine": "pure-python",
        "source_dir": str(Path(input_dir)),
        "source_files": source_files,
        "stats": result["stats"],
        "output_counts": counts,
        "quality": {
            "status": "FAIL" if checks_failed else ("WARN" if checks_warned else "PASS"),
            "passed": sum(1 for check in checks if check["status"] == "PASS"),
            "warned": checks_warned,
            "failed": checks_failed,
            "checks": checks,
        },
        "dataset_sha256": dataset_sha256(result),
        "outputs": {
            "bronze": str(bronze_path),
            "silver": str(silver_path),
            "quarantine": str(quarantine_path),
            "gold_jsonl": str(gold_jsonl_path),
            "gold_csv": str(gold_csv_path),
            "quality_report": str(quality_path),
        },
        "notes": (
            "Ejecución local pura, no Parquet ni AWS. Spark escribe Parquet en Glue; "
            "este runner existe para probar reglas sin credenciales."
        ),
    }

    quality_path.parent.mkdir(parents=True, exist_ok=True)
    quality_path.write_text(
        json.dumps(summary["quality"], indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    summary["paths"] = {"summary": str(summary_path)}
    return summary
