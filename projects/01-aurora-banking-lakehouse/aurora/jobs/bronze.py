"""Bronze job: land every raw CSV as Parquet plus an untouched raw copy."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from aurora.config import RunConfig

TABLES = ("transactions", "accounts", "branches", "merchants")


def run(spark: SparkSession, config: RunConfig) -> dict[str, object]:
    warehouse = Path(config.warehouse)
    bronze_dir = warehouse / "bronze"
    ingested_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    ingest_date = config.ingest_date.isoformat()
    raw_copy_dir = bronze_dir / "_raw"
    raw_copy_dir.mkdir(parents=True, exist_ok=True)

    rows: dict[str, int] = {}
    for table in TABLES:
        source = Path(config.input_dir) / f"{table}.csv"
        if not source.exists():
            raise FileNotFoundError(f"missing input file: {source}")
        raw = (
            spark.read.option("header", True)
            .option("inferSchema", False)
            .option("mode", "PERMISSIVE")
            .csv(str(source))
            .withColumn("_source_file", F.lit(source.name))
            .withColumn("_ingest_date", F.lit(ingest_date).cast("date"))
            .withColumn("_ingested_at", F.lit(ingested_at).cast("timestamp"))
        )
        rows[table] = raw.count()
        raw.write.mode("overwrite").partitionBy("_ingest_date").parquet(str(bronze_dir / table))
        shutil.copy2(source, raw_copy_dir / f"{table}.csv")

    metrics: dict[str, object] = {
        "ingest_date": ingest_date,
        "ingested_at": ingested_at,
        "rows": rows,
        "total_rows": sum(rows.values()),
        "raw_copy_dir": str(raw_copy_dir),
    }
    return metrics
