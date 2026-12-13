"""Small end-to-end Spark test of the local pipeline."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from pyspark.sql import SparkSession

from aurora.config import RunConfig
from aurora.pipeline import run_pipeline


def test_small_pipeline_end_to_end(tmp_path: Path, spark: SparkSession) -> None:
    config = RunConfig(
        input_dir=tmp_path / "raw",
        warehouse=tmp_path / "warehouse",
        rows=600,
        seed=13,
        as_of=date(2026, 12, 1),
        ingest_date=date(2026, 12, 2),
        master="local[2]",
    )
    result = run_pipeline(config, stage="all", clean=True, spark=spark)

    generation = result["generation"]
    assert isinstance(generation, dict)
    assert generation["base_rows"] == 600
    assert generation["total_rows"] == 624

    stages = result["stages"]
    assert isinstance(stages, dict)
    silver_metrics = stages["silver"]
    assert isinstance(silver_metrics, dict)
    assert silver_metrics["valid_count"] == 600
    assert silver_metrics["quarantine_count"] == 12
    assert silver_metrics["duplicate_rows_removed"] == 12

    gold_metrics = stages["gold"]
    assert isinstance(gold_metrics, dict)
    for table, count in gold_metrics["tables"].items():
        assert count > 0, table
        assert (config.warehouse / "gold" / table).exists()
    assert gold_metrics["snapshot_date"].startswith("2026-")
    assert gold_metrics["snapshot_date"] <= config.as_of.isoformat()

    silver_dir = config.warehouse / "silver" / "transactions"
    assert any(path.name.startswith("txn_date=") for path in silver_dir.iterdir())

    for table, partition in (
        ("daily_branch_kpis", "txn_date="),
        ("customer_balance_daily", "balance_date="),
        ("merchant_risk", "snapshot_date="),
    ):
        table_dir = config.warehouse / "gold" / table
        assert any(path.name.startswith(partition) for path in table_dir.iterdir())

    analytics_dir = config.warehouse / "analytics"
    assert len([path for path in analytics_dir.iterdir() if path.is_dir()]) == 5

    summary_path = config.warehouse / "_metadata" / "run_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["seed"] == 13
    assert summary["stages"]["silver"]["valid_count"] == 600

    gold_counts = {
        table: spark.read.parquet(str(config.warehouse / "gold" / table)).count()
        for table in gold_metrics["tables"]
    }
    assert gold_counts == gold_metrics["tables"]
