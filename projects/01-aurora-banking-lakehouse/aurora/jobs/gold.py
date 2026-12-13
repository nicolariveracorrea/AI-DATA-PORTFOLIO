"""Gold job: build the three analytical Parquet tables."""

from __future__ import annotations

from pathlib import Path

from pyspark.sql import SparkSession

from aurora.config import RunConfig
from aurora.jobs.common import read_latest_bronze, write_json
from aurora.transforms import build_gold_tables


def run(spark: SparkSession, config: RunConfig) -> dict[str, object]:
    silver_path = Path(config.warehouse) / "silver" / "transactions"
    if not silver_path.exists():
        raise FileNotFoundError(
            f"silver table not found: {silver_path}. Run the silver stage first."
        )
    valid = spark.read.parquet(str(silver_path))
    accounts = read_latest_bronze(spark, config.warehouse, "accounts")
    gold = build_gold_tables(valid, accounts)

    tables = {
        "daily_branch_kpis": (gold.daily_branch_kpis, "txn_date"),
        "customer_balance_daily": (gold.customer_balance_daily, "balance_date"),
        "merchant_risk": (gold.merchant_risk, "snapshot_date"),
    }
    counts: dict[str, int] = {}
    for name, (frame, partition_column) in tables.items():
        counts[name] = frame.count()
        frame.write.mode("overwrite").partitionBy(partition_column).parquet(
            str(Path(config.warehouse) / "gold" / name)
        )

    snapshot = gold.merchant_risk.select("snapshot_date").limit(1).first()["snapshot_date"]
    metrics: dict[str, object] = {
        "tables": counts,
        "total_rows": sum(counts.values()),
        "snapshot_date": str(snapshot),
    }
    write_json(Path(config.warehouse) / "_metadata" / "gold_metrics.json", metrics)
    return metrics
