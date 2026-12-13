#!/usr/bin/env python3
"""Demo local ATLAS: pipeline puro por defecto y PySpark si está disponible.

Uso:
    python3 scripts/run_local.py --input data/raw --output .local/atlas --clean
    python3 scripts/run_local.py --engine spark --input data/raw --output .local/spark

`auto` usa Spark solo si `pyspark` y `java` están instalados; en caso contrario
ejecuta el pipeline puro, que no requiere dependencias externas.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GLUE_JOBS = PROJECT_ROOT / "glue_jobs"
if str(GLUE_JOBS) not in sys.path:
    sys.path.insert(0, str(GLUE_JOBS))


def _spark_available() -> bool:
    return importlib.util.find_spec("pyspark") is not None and shutil.which("java") is not None


def _run_pure(input_dir: Path, output_dir: Path, run_id: str, clean: bool) -> dict[str, Any]:
    from local_pipeline import run_local_pipeline

    return run_local_pipeline(input_dir, output_dir, run_id=run_id, clean=clean)


def _run_spark(input_dir: Path, output_dir: Path, run_id: str, clean: bool) -> dict[str, Any]:
    from pyspark.sql import SparkSession, functions as F

    from atlas_core import BILLABLE_STATUSES
    from spark_pipeline import run_bronze, run_gold, run_silver

    if clean and output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    spark = (
        SparkSession.builder.master("local[2]")
        .appName(f"atlas-local-{run_id}")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")
        .config("spark.driver.memory", "1g")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.warehouse.dir", str(output_dir / "_warehouse"))
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    try:
        bronze_path = output_dir / "bronze" / "orders.parquet"
        silver_path = output_dir / "silver" / "orders.parquet"
        quarantine_path = output_dir / "quarantine" / "orders.parquet"
        gold_path = output_dir / "gold" / "daily_sales.parquet"

        bronze_metrics = run_bronze(
            spark, str(input_dir), str(bronze_path), str(output_dir / "quarantine" / "raw")
        )
        silver_metrics = run_silver(
            spark, str(bronze_path), str(silver_path), str(quarantine_path)
        )
        gold_metrics = run_gold(spark, str(silver_path), str(gold_path))

        silver = spark.read.parquet(str(silver_path))
        billable = silver.filter(F.col("status").isin(*BILLABLE_STATUSES)).withColumn(
            "revenue_cents",
            F.round(F.col("unit_price") * 100).cast("long") * F.col("quantity"),
        )
        expected = billable.agg(
            F.coalesce(F.sum("revenue_cents"), F.lit(0)).alias("revenue")
        ).first()["revenue"]
        duplicate_ids = (
            silver.groupBy("order_id").count().filter(F.col("count") > 1).count()
        )
        checks = [
            {
                "name": "silver_unique_order_ids",
                "status": "PASS" if duplicate_ids == 0 else "FAIL",
                "observed": duplicate_ids,
                "expected": 0,
            },
            {
                "name": "gold_revenue_matches_silver",
                "status": (
                    "PASS" if int(gold_metrics["gross_revenue_cents"]) == int(expected or 0) else "FAIL"
                ),
                "observed": int(gold_metrics["gross_revenue_cents"]),
                "expected": int(expected or 0),
            },
        ]
        failed = sum(1 for check in checks if check["status"] == "FAIL")
        summary = {
            "run_id": run_id,
            "engine": "pyspark",
            "spark_version": spark.version,
            "source_dir": str(input_dir),
            "stats": {**bronze_metrics, **silver_metrics, **gold_metrics},
            "quality": {
                "status": "FAIL" if failed else "PASS",
                "checks": checks,
            },
            "outputs": {
                "bronze": str(bronze_path),
                "silver": str(silver_path),
                "quarantine": str(quarantine_path),
                "gold": str(gold_path),
            },
            "notes": "Parquet local con PySpark. No se usó AWS; las rutas s3:// no se ejercitaron.",
        }
        (output_dir / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return summary
    finally:
        spark.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=str(PROJECT_ROOT / "data" / "raw"))
    parser.add_argument("--output", default=str(PROJECT_ROOT / ".local" / "atlas"))
    parser.add_argument(
        "--engine",
        choices=("auto", "pure", "spark"),
        default="auto",
        help="auto usa Spark si pyspark y java existen; pure no requiere dependencias.",
    )
    parser.add_argument("--run-id", default="local-demo")
    parser.add_argument("--clean", action="store_true", help="Borra el directorio de salida.")
    args = parser.parse_args(argv)

    input_dir = Path(args.input).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()
    if not input_dir.is_dir():
        parser.error(f"el directorio de entrada no existe: {input_dir}")

    engine = args.engine
    if engine == "auto":
        engine = "spark" if _spark_available() else "pure"
    if engine == "spark" and not _spark_available():
        print(
            "ERROR: --engine spark requiere pyspark y java. "
            "Instala requirements-spark.txt o usa --engine pure.",
            file=sys.stderr,
        )
        return 2

    try:
        if engine == "spark":
            summary = _run_spark(input_dir, output_dir, args.run_id, args.clean)
        else:
            summary = _run_pure(input_dir, output_dir, args.run_id, args.clean)
    except Exception as exc:  # noqa: BLE001 - CLI debe devolver un error legible
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, indent=2, ensure_ascii=False))
    quality = summary.get("quality", {})
    return 1 if quality.get("status") == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
