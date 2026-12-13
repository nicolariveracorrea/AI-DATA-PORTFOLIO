"""Silver job: deduplicate, type, enrich, validate and quarantine transactions."""

from __future__ import annotations

from pathlib import Path

from pyspark.sql import SparkSession

from aurora.config import RunConfig
from aurora.jobs.common import read_latest_bronze, write_json
from aurora.transforms import prepare_silver


def run(spark: SparkSession, config: RunConfig) -> dict[str, object]:
    transactions = read_latest_bronze(spark, config.warehouse, "transactions")
    accounts = read_latest_bronze(spark, config.warehouse, "accounts")
    branches = read_latest_bronze(spark, config.warehouse, "branches")
    merchants = read_latest_bronze(spark, config.warehouse, "merchants")

    frames = prepare_silver(
        transactions=transactions,
        accounts=accounts,
        branches=branches,
        merchants=merchants,
        as_of=config.as_of,
    )
    valid = frames.valid.cache()
    quarantine = frames.quarantine.cache()
    try:
        raw_count = transactions.count()
        valid_count = valid.count()
        quarantine_count = quarantine.count()
        reason_rows = (
            quarantine.selectExpr("explode(reasons) AS reason")
            .groupBy("reason")
            .count()
            .orderBy("reason")
            .collect()
        )
        reasons = {row["reason"]: row["count"] for row in reason_rows}

        valid.write.mode("overwrite").partitionBy("txn_date").parquet(
            str(Path(config.warehouse) / "silver" / "transactions")
        )
        quarantine.write.mode("overwrite").partitionBy("quarantine_date").parquet(
            str(Path(config.warehouse) / "silver" / "quarantine")
        )
    finally:
        valid.unpersist()
        quarantine.unpersist()

    deduplicated_count = valid_count + quarantine_count
    metrics: dict[str, object] = {
        "raw_count": raw_count,
        "deduplicated_count": deduplicated_count,
        "duplicate_rows_removed": raw_count - deduplicated_count,
        "valid_count": valid_count,
        "quarantine_count": quarantine_count,
        "quarantine_rate": round(quarantine_count / raw_count, 6) if raw_count else 0.0,
        "reasons": reasons,
        "as_of": config.as_of.isoformat(),
    }
    write_json(Path(config.warehouse) / "_metadata" / "silver_metrics.json", metrics)
    return metrics
