#!/usr/bin/env python3
"""Exporta los marts de ODYSSEY (DuckDB) a CSV para Power BI.

Uso:
    make export
    # o
    .venv/bin/python scripts/export_marts.py

Genera powerbi/exports/*.csv y un manifest.json con filas, columnas y SHA-256
de cada archivo. No inventa datos: si una tabla no existe, falla y pide ejecutar
`make build`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(
    os.environ.get(
        "ODYSSEY_DUCKDB_PATH",
        PROJECT_ROOT / "odyssey" / "target" / "odyssey.duckdb",
    )
)
EXPORT_DIR = PROJECT_ROOT / "powerbi" / "exports"

EXPORTS = [
    ("DimCustomers", "odyssey_marts.dim_customers", "customer_key"),
    ("DimProducts", "odyssey_marts.dim_products", "product_key"),
    ("DimDates", "odyssey_marts.dim_dates", "date_key"),
    ("FctVentas", "odyssey_marts.fct_ventas", "order_line_id"),
    ("MartIngresos", "odyssey_marts.mart_ingresos", "year_month, channel"),
    ("MartRentabilidad", "odyssey_marts.mart_rentabilidad", "year_month, margin_rank"),
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    if not DB_PATH.exists():
        raise SystemExit(
            f"No existe {DB_PATH}. Ejecuta `make build` antes de exportar."
        )

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    for stale in EXPORT_DIR.glob("*.csv"):
        stale.unlink()

    con = duckdb.connect(str(DB_PATH), read_only=True)
    manifest: dict[str, object] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_database": str(DB_PATH.relative_to(PROJECT_ROOT)),
        "dbt_target": "dev (DuckDB)",
        "tables": {},
    }

    try:
        for name, relation, order_by in EXPORTS:
            columns = [
                row[0]
                for row in con.execute(f"describe {relation}").fetchall()
            ]
            rows = con.execute(
                f"select * from {relation} order by {order_by}"
            ).fetchall()

            target = EXPORT_DIR / f"{name}.csv"
            with target.open("w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.writer(fh, lineterminator="\n")
                writer.writerow(columns)
                for row in rows:
                    writer.writerow(
                        [
                            value.isoformat() if hasattr(value, "isoformat") else value
                            for value in row
                        ]
                    )

            manifest["tables"][name] = {  # type: ignore[index]
                "source": relation,
                "file": target.name,
                "rows": len(rows),
                "columns": len(columns),
                "bytes": target.stat().st_size,
                "sha256": sha256(target),
            }
            print(f"{name:18} {len(rows):>7,} filas  {len(columns):>2} columnas  {target.name}")
    finally:
        con.close()

    manifest_path = EXPORT_DIR / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Manifest: {manifest_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
