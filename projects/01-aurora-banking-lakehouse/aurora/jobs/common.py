"""Shared helpers for the local lakehouse jobs."""

from __future__ import annotations

import json
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession

from aurora.transforms import select_latest_ingest


def read_latest_bronze(spark: SparkSession, warehouse: Path, table: str) -> DataFrame:
    path = Path(warehouse) / "bronze" / table
    if not path.exists():
        raise FileNotFoundError(f"bronze table not found: {path}. Run the bronze stage first.")
    return select_latest_ingest(spark.read.parquet(str(path)))


def write_json(path: Path, payload: dict[str, object]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
